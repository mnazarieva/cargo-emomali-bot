import os
import json
import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

TOKEN = os.environ.get("BOT_TOKEN", "")
SB_URL = os.environ.get("SB_URL", "https://tdzgwouilobcwoeasqst.supabase.co")
SB_KEY = os.environ.get("SB_KEY", "")

HEADERS = {
    "apikey": SB_KEY,
    "Authorization": f"Bearer {SB_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

# User sessions
sessions = {}

ROLES = {
    "warehouse": {"name": "Кладовщик", "pin": "2021"},
    "courier1":  {"name": "Курьер 1",  "pin": "0000"},
    "courier2":  {"name": "Курьер 2",  "pin": "1111"},
    "courier3":  {"name": "Курьер 3",  "pin": "2222"},
    "cashier":   {"name": "Кассир",    "pin": "0202"},
}

async def sb_get(table: str, query: str = "") -> list:
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{SB_URL}/rest/v1/{table}{query}", headers=HEADERS)
        return r.json() if r.status_code == 200 else []

async def sb_patch(table: str, query: str, data: dict) -> bool:
    async with httpx.AsyncClient() as client:
        r = await client.patch(f"{SB_URL}/rest/v1/{table}{query}", headers=HEADERS, json=data)
        return r.status_code in [200, 204]

async def sb_post(table: str, data: dict) -> dict:
    async with httpx.AsyncClient() as client:
        r = await client.post(f"{SB_URL}/rest/v1/{table}", headers=HEADERS, json=data)
        return r.json()[0] if r.status_code == 201 else {}

def get_session(uid):
    return sessions.get(uid, {})

def set_session(uid, data):
    sessions[uid] = data

# ── KEYBOARDS ─────────────────────────────────────────────────────────────

def main_keyboard(role):
    if role == "warehouse":
        return ReplyKeyboardMarkup([
            ["📦 Грузы на складе", "✅ Принять груз"],
            ["📤 Выдать товар",    "🔍 Найти груз"],
        ], resize_keyboard=True)
    elif role in ["courier1", "courier2", "courier3"]:
        return ReplyKeyboardMarkup([
            ["🚐 Мои доставки", "✅ Товар доставлен"],
            ["💰 Сдать деньги", "🔍 Найти клиента"],
        ], resize_keyboard=True)
    elif role == "cashier":
        return ReplyKeyboardMarkup([
            ["💰 Принять оплату", "📋 История платежей"],
            ["👥 Должники",       "💱 Текущий курс"],
        ], resize_keyboard=True)
    return ReplyKeyboardMarkup([["🏠 Главное меню"]], resize_keyboard=True)

# ── START / LOGIN ──────────────────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    set_session(uid, {"state": "choose_role"})
    keyboard = [
        [InlineKeyboardButton("🏭 Кладовщик", callback_data="role_warehouse")],
        [InlineKeyboardButton("🚐 Курьер 1",  callback_data="role_courier1"),
         InlineKeyboardButton("🚐 Курьер 2",  callback_data="role_courier2")],
        [InlineKeyboardButton("🚐 Курьер 3",  callback_data="role_courier3")],
        [InlineKeyboardButton("💵 Кассир",    callback_data="role_cashier")],
    ]
    await update.message.reply_text(
        "🚢 *CARGO EMOMALI*\nСистема учёта грузов\n\nВыберите вашу роль:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    data = query.data

    if data.startswith("role_"):
        role = data[5:]
        set_session(uid, {"state": "enter_pin", "role": role})
        await query.edit_message_text(
            f"Роль: *{ROLES[role]['name']}*\n\nВведите ваш PIN-код:",
            parse_mode="Markdown"
        )

    elif data.startswith("deliver_"):
        dispatch_id = data[8:]
        session = get_session(uid)
        set_session(uid, {**session, "state": "confirm_deliver", "dispatch_id": dispatch_id})
        keyboard = [
            [InlineKeyboardButton("✅ Оплачен", callback_data=f"paid_{dispatch_id}"),
             InlineKeyboardButton("❌ Не оплачен", callback_data=f"unpaid_{dispatch_id}")],
        ]
        await query.edit_message_text(
            "Клиент оплатил при получении?",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

    elif data.startswith("paid_") or data.startswith("unpaid_"):
        paid = data.startswith("paid_")
        dispatch_id = data[5:] if paid else data[7:]
        pay_status = "paid" if paid else "courier"
        ok = await sb_patch("dispatches", f"?id=eq.{dispatch_id}", {"pay_status": pay_status})
        # Also update goods status
        dispatches = await sb_get("dispatches", f"?id=eq.{dispatch_id}")
        if dispatches:
            goods_id = dispatches[0].get("goods_id")
            if goods_id:
                await sb_patch("goods", f"?id=eq.{goods_id}", {"status": "delivered"})
        msg = "✅ Доставка подтверждена! Оплата получена." if paid else "📋 Записано. Оплата ожидается."
        await query.edit_message_text(msg)

    elif data.startswith("receive_"):
        goods_id = data[8:]
        ok = await sb_patch("goods", f"?id=eq.{goods_id}", {"status": "warehouse", "received_by_warehouse": True})
        if ok:
            await query.edit_message_text("✅ Груз принят на склад!")
        else:
            await query.edit_message_text("❌ Ошибка. Попробуйте снова.")

    elif data.startswith("dispatch_"):
        goods_id = data[9:]
        session = get_session(uid)
        set_session(uid, {**session, "state": "dispatch_type", "goods_id": goods_id})
        keyboard = [
            [InlineKeyboardButton("🚶 Самовывоз", callback_data=f"dtype_self_{goods_id}")],
            [InlineKeyboardButton("🚐 Курьер",    callback_data=f"dtype_courier_{goods_id}")],
        ]
        await query.edit_message_text("Как выдаётся товар?", reply_markup=InlineKeyboardMarkup(keyboard))

    elif data.startswith("dtype_"):
        parts = data.split("_", 2)
        dtype = parts[1]
        goods_id = parts[2]
        session = get_session(uid)
        new_status = "delivered" if dtype == "self" else "courier"
        pay_status = "paid" if dtype == "self" else "courier"
        await sb_patch("goods", f"?id=eq.{goods_id}", {"status": new_status})
        # Create dispatch record
        goods = await sb_get("goods", f"?id=eq.{goods_id}")
        if goods:
            g = goods[0]
            await sb_post("dispatches", {
                "goods_id": goods_id,
                "client_id": g.get("client_id"),
                "dispatch_type": dtype,
                "total_usd": g.get("price_usd", 0),
                "total_som": g.get("price_som", 0),
                "exchange_rate": g.get("exchange_rate", 10.85),
                "pay_status": pay_status,
                "created_by": f"bot_{session.get('role','')}",
            })
        icon = "🚶" if dtype == "self" else "🚐"
        msg = f"{icon} Товар выдан! Статус обновлён."
        await query.edit_message_text(msg)

# ── MESSAGE HANDLER ────────────────────────────────────────────────────────

async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.message.text.strip()
    session = get_session(uid)
    state = session.get("state", "")

    # PIN CHECK
    if state == "enter_pin":
        role = session.get("role")
        if text == ROLES[role]["pin"]:
            set_session(uid, {"state": "main", "role": role, "name": ROLES[role]["name"]})
            await update.message.reply_text(
                f"✅ Добро пожаловать, *{ROLES[role]['name']}*!\n\nВыберите действие:",
                parse_mode="Markdown",
                reply_markup=main_keyboard(role)
            )
        else:
            await update.message.reply_text("❌ Неверный PIN. Попробуйте снова или нажмите /start")
        return

    role = session.get("role", "")
    if not role:
        await start(update, context)
        return

    # ── WAREHOUSE ──────────────────────────────────────────────────────────
    if role == "warehouse":
        if text == "📦 Грузы на складе":
            goods = await sb_get("goods", "?status=eq.warehouse&order=created_at.desc&limit=20")
            if not goods:
                await update.message.reply_text("🏭 Склад пуст")
                return
            clients = await sb_get("clients", "")
            client_map = {c["id"]: c["name"] for c in clients}
            msg = f"📦 *На складе: {len(goods)} позиций*\n\n"
            for g in goods[:15]:
                cname = client_map.get(g.get("client_id"), "—")
                msg += f"• {cname} — {g.get('description','')}\n"
                msg += f"  💰 {g.get('price_som',0)} сом | ⚖️ {g.get('weight_kg',0)} кг\n\n"
            await update.message.reply_text(msg, parse_mode="Markdown")

        elif text == "✅ Принять груз":
            goods = await sb_get("goods", "?status=eq.expected&order=arrived_date.asc&limit=10")
            if not goods:
                await update.message.reply_text("✅ Нет ожидаемых грузов")
                return
            clients = await sb_get("clients", "")
            client_map = {c["id"]: c["name"] for c in clients}
            await update.message.reply_text("📋 *Ожидаемые грузы:*", parse_mode="Markdown")
            for g in goods:
                cname = client_map.get(g.get("client_id"), "—")
                keyboard = [[InlineKeyboardButton(
                    f"✅ Принять {g.get('track_num','')}", callback_data=f"receive_{g['id']}"
                )]]
                await update.message.reply_text(
                    f"👤 {cname}\n📦 {g.get('description','')}\n⚖️ {g.get('weight_kg',0)} кг",
                    reply_markup=InlineKeyboardMarkup(keyboard)
                )

        elif text == "📤 Выдать товар":
            goods = await sb_get("goods", "?status=eq.warehouse&order=created_at.desc&limit=15")
            if not goods:
                await update.message.reply_text("🏭 Нет товаров на складе")
                return
            clients = await sb_get("clients", "")
            client_map = {c["id"]: c["name"] for c in clients}
            await update.message.reply_text("📤 *Выберите товар для выдачи:*", parse_mode="Markdown")
            for g in goods:
                cname = client_map.get(g.get("client_id"), "—")
                keyboard = [[InlineKeyboardButton(
                    f"📤 Выдать", callback_data=f"dispatch_{g['id']}"
                )]]
                await update.message.reply_text(
                    f"👤 *{cname}*\n📦 {g.get('description','')}\n💰 {g.get('price_som',0)} сом",
                    parse_mode="Markdown",
                    reply_markup=InlineKeyboardMarkup(keyboard)
                )

        elif text == "🔍 Найти груз":
            set_session(uid, {**session, "state": "search_goods"})
            await update.message.reply_text("Введите имя клиента для поиска:")

        elif state == "search_goods":
            clients = await sb_get("clients", f"?name=ilike.*{text}*")
            if not clients:
                await update.message.reply_text("❌ Клиент не найден")
                set_session(uid, {**session, "state": "main"})
                return
            client_ids = [c["id"] for c in clients]
            msg = f"🔍 Результаты по '{text}':\n\n"
            for cid in client_ids[:3]:
                goods = await sb_get("goods", f"?client_id=eq.{cid}&order=created_at.desc&limit=5")
                cname = next((c["name"] for c in clients if c["id"] == cid), "—")
                for g in goods:
                    msg += f"👤 {cname}\n📦 {g.get('description','')}\n"
                    msg += f"📊 {g.get('status','')}\n💰 {g.get('price_som',0)} сом\n\n"
            await update.message.reply_text(msg)
            set_session(uid, {**session, "state": "main"})

    # ── COURIER ───────────────────────────────────────────────────────────
    elif role in ["courier1", "courier2", "courier3"]:
        courier_name = ROLES[role]["name"]

        if text == "🚐 Мои доставки":
            dispatches = await sb_get("dispatches",
                f"?pay_status=eq.courier&order=created_at.desc&limit=20")
            if not dispatches:
                await update.message.reply_text("✅ Нет активных доставок")
                return
            clients = await sb_get("clients", "")
            client_map = {c["id"]: c["name"] for c in clients}
            msg = f"🚐 *Активных доставок: {len(dispatches)}*\n\n"
            total = 0
            for d in dispatches:
                cname = client_map.get(d.get("client_id"), "—")
                som = float(d.get("total_som", 0))
                total += som
                msg += f"👤 {cname} — {som:,.0f} сом\n"
            msg += f"\n💰 *Итого к получению: {total:,.0f} сом*"
            await update.message.reply_text(msg, parse_mode="Markdown")

        elif text == "✅ Товар доставлен":
            dispatches = await sb_get("dispatches",
                "?pay_status=eq.courier&order=created_at.desc&limit=10")
            if not dispatches:
                await update.message.reply_text("✅ Нет активных доставок")
                return
            clients = await sb_get("clients", "")
            client_map = {c["id"]: c["name"] for c in clients}
            await update.message.reply_text("Выберите доставку:", )
            for d in dispatches:
                cname = client_map.get(d.get("client_id"), "—")
                keyboard = [[InlineKeyboardButton(
                    f"✅ {cname} доставлен", callback_data=f"deliver_{d['id']}"
                )]]
                await update.message.reply_text(
                    f"👤 {cname}\n💰 {d.get('total_som',0)} сом",
                    reply_markup=InlineKeyboardMarkup(keyboard)
                )

        elif text == "💰 Сдать деньги":
            dispatches = await sb_get("dispatches", "?pay_status=eq.paid&order=created_at.desc&limit=50")
            total = sum(float(d.get("total_som", 0)) for d in dispatches)
            await update.message.reply_text(
                f"💰 *Сводка для сдачи*\n\nДоставлено и оплачено: {len(dispatches)} позиций\n"
                f"Итого: *{total:,.0f} сом*\n\nСообщите кассиру эту сумму.",
                parse_mode="Markdown"
            )

        elif text == "🔍 Найти клиента":
            set_session(uid, {**session, "state": "search_client"})
            await update.message.reply_text("Введите имя клиента:")

        elif state == "search_client":
            clients = await sb_get("clients", f"?name=ilike.*{text}*")
            if not clients:
                await update.message.reply_text("❌ Не найден")
            else:
                c = clients[0]
                await update.message.reply_text(
                    f"👤 *{c['name']}*\n📞 {c.get('phone','—')}\n📍 {c.get('address','—')}",
                    parse_mode="Markdown"
                )
            set_session(uid, {**session, "state": "main"})

    # ── CASHIER ───────────────────────────────────────────────────────────
    elif role == "cashier":
        if text == "💰 Принять оплату":
            set_session(uid, {**session, "state": "pay_client"})
            await update.message.reply_text("Введите имя клиента:")

        elif state == "pay_client":
            clients = await sb_get("clients", f"?name=ilike.*{text}*")
            if not clients:
                await update.message.reply_text("❌ Клиент не найден. Попробуйте снова:")
                return
            c = clients[0]
            set_session(uid, {**session, "state": "pay_amount", "pay_client_id": c["id"], "pay_client_name": c["name"]})
            await update.message.reply_text(f"👤 {c['name']}\nВведите сумму оплаты (сомони):")

        elif state == "pay_amount":
            try:
                amount = float(text.replace(" ", "").replace(",", "."))
                client_id = session.get("pay_client_id")
                client_name = session.get("pay_client_name")
                await sb_post("payments", {
                    "client_id": client_id,
                    "amount_som": amount,
                    "method": "cash_som",
                    "receiver": "cashier",
                    "note": f"Принято через бот",
                    "created_by": f"bot_{role}",
                })
                await update.message.reply_text(
                    f"✅ Оплата принята!\n👤 {client_name}\n💰 {amount:,.0f} сом",
                    reply_markup=main_keyboard(role)
                )
                set_session(uid, {**session, "state": "main"})
            except:
                await update.message.reply_text("❌ Неверная сумма. Введите число:")

        elif text == "👥 Должники":
            clients = await sb_get("clients", "")
            dispatches = await sb_get("dispatches", "")
            payments = await sb_get("payments", "")
            debtors = []
            for c in clients:
                owed = sum(float(d.get("total_som", 0)) for d in dispatches if d.get("client_id") == c["id"])
                paid = sum(float(p.get("amount_som", 0)) for p in payments if p.get("client_id") == c["id"])
                debt = owed - paid
                if debt > 0:
                    debtors.append((c["name"], c.get("phone", ""), debt))
            if not debtors:
                await update.message.reply_text("✅ Должников нет!")
                return
            debtors.sort(key=lambda x: x[2], reverse=True)
            msg = f"⚠️ *Должники ({len(debtors)})*\n\n"
            total_debt = 0
            for name, phone, debt in debtors[:15]:
                msg += f"👤 {name} {phone}\n💳 {debt:,.0f} сом\n\n"
                total_debt += debt
            msg += f"*Итого долгов: {total_debt:,.0f} сом*"
            await update.message.reply_text(msg, parse_mode="Markdown")

        elif text == "📋 История платежей":
            payments = await sb_get("payments", "?order=created_at.desc&limit=10")
            clients = await sb_get("clients", "")
            client_map = {c["id"]: c["name"] for c in clients}
            if not payments:
                await update.message.reply_text("Платежей нет")
                return
            msg = "📋 *Последние платежи:*\n\n"
            for p in payments:
                cname = client_map.get(p.get("client_id"), "—")
                msg += f"👤 {cname} — {float(p.get('amount_som',0)):,.0f} сом\n"
            await update.message.reply_text(msg, parse_mode="Markdown")

        elif text == "💱 Текущий курс":
            rates = await sb_get("rates", "?order=created_at.desc&limit=1")
            if rates:
                await update.message.reply_text(f"💱 Текущий курс: *1$ = {rates[0]['rate']} сом*", parse_mode="Markdown")
            else:
                await update.message.reply_text("💱 Курс не установлен")

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))
    print("Bot started!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
