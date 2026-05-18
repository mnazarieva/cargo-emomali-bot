import os
import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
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

sessions = {}

ROLES = {
    "warehouse": {"name": "Кладовщик", "pin": "2021"},
    "courier1":  {"name": "Курьер 1",  "pin": "0000"},
    "courier2":  {"name": "Курьер 2",  "pin": "1111"},
    "courier3":  {"name": "Курьер 3",  "pin": "2222"},
    "cashier":   {"name": "Кассир",    "pin": "0202"},
}

PAY_LABELS = {
    "cash_som": "Наличные (сом)",
    "cash_usd": "Наличные ($)",
    "dc":       "DC кошелёк",
    "alif":     "Alif кошелёк",
    "debt":     "Долг",
    "dubai":    "Оплачен в Дубае",
}

async def sb_get(table, query=""):
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(f"{SB_URL}/rest/v1/{table}{query}", headers=HEADERS)
        return r.json() if r.status_code == 200 else []

async def sb_patch(table, query, data):
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.patch(f"{SB_URL}/rest/v1/{table}{query}", headers=HEADERS, json=data)
        return r.status_code in [200, 204]

async def sb_post(table, data):
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(f"{SB_URL}/rest/v1/{table}", headers=HEADERS, json=data)
        if r.status_code == 201:
            res = r.json()
            return res[0] if isinstance(res, list) else res
        return {}

async def get_rate():
    rates = await sb_get("rates", "?order=created_at.desc&limit=1")
    return float(rates[0]["rate"]) if rates else 10.85

def gs(uid): return sessions.get(uid, {})
def ss(uid, d): sessions[uid] = d
def fmt(n):
    try: return f"{float(n):,.0f}"
    except: return "0"

def wh_kb():
    return ReplyKeyboardMarkup([
        ["📋 По накладной",   "📦 Все на складе"],
        ["📤 Выдать товар",   "✅ Принять груз"],
        ["📊 Остатки склада", "🔍 Найти клиента"],
    ], resize_keyboard=True)

def co_kb():
    return ReplyKeyboardMarkup([
        ["🚐 Мои доставки", "✅ Доставлено"],
        ["💰 Сдать деньги", "🔍 Найти клиента"],
    ], resize_keyboard=True)

def ca_kb():
    return ReplyKeyboardMarkup([
        ["💰 Принять оплату", "👥 Должники"],
        ["📋 Платежи",        "💱 Курс"],
    ], resize_keyboard=True)

def main_kb(role):
    if role == "warehouse": return wh_kb()
    if role.startswith("courier"): return co_kb()
    return ca_kb()

def pay_inline():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💵 Наличные (сом)", callback_data="pm_cash_som")],
        [InlineKeyboardButton("💵 Наличные ($)",   callback_data="pm_cash_usd")],
        [InlineKeyboardButton("📱 DC кошелёк",     callback_data="pm_dc")],
        [InlineKeyboardButton("📱 Alif кошелёк",   callback_data="pm_alif")],
        [InlineKeyboardButton("⏳ Долг / Потом",   callback_data="pm_debt")],
        [InlineKeyboardButton("✅ Уже в Дубае",    callback_data="pm_dubai")],
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ss(uid, {"state": "choose_role"})
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🏭 Кладовщик", callback_data="role_warehouse")],
        [InlineKeyboardButton("🚐 Курьер 1",  callback_data="role_courier1"),
         InlineKeyboardButton("🚐 Курьер 2",  callback_data="role_courier2")],
        [InlineKeyboardButton("🚐 Курьер 3",  callback_data="role_courier3")],
        [InlineKeyboardButton("💵 Кассир",    callback_data="role_cashier")],
    ])
    await update.message.reply_text("🚢 *CARGO EMOMALI*\nВыберите роль:", parse_mode="Markdown", reply_markup=kb)

async def finish_dispatch(uid, context, reply_to, method, amount_som, amount_usd=0):
    s = gs(uid)
    g = s.get("disp_goods", {})
    c = s.get("disp_client", {})
    goods_id = s.get("disp_goods_id")
    dtype = s.get("disp_type", "selfpick")
    rate = await get_rate()
    if amount_som == 0:
        amount_som = float(g.get("price_som", 0))
    new_status = "delivered" if dtype == "selfpick" else "courier"
    pay_status = "paid" if method not in ["debt","dubai","courier"] else method
    if dtype == "courier" and method not in ["debt","dubai"]:
        pay_status = "courier"
    await sb_patch("goods", f"?id=eq.{goods_id}", {"status": new_status})
    await sb_post("dispatches", {
        "goods_id": goods_id,
        "client_id": g.get("client_id"),
        "dispatch_type": dtype,
        "total_usd": g.get("price_usd", 0),
        "total_som": amount_som,
        "exchange_rate": rate,
        "pay_status": pay_status,
        "created_by": f"bot_{s.get('role','')}",
    })
    if method not in ["debt","dubai"] and amount_som > 0:
        await sb_post("payments", {
            "client_id": g.get("client_id"),
            "amount_som": amount_som,
            "amount_usd": amount_usd or None,
            "method": method,
            "receiver": s.get("role",""),
            "note": "Выдача через бот",
            "created_by": f"bot_{s.get('role','')}",
        })
    ss(uid, {**s, "state": "main"})
    icon = "🚶" if dtype == "selfpick" else "🚐"
    msg = (f"✅ *Выдача оформлена!*\n👤 {c.get('name','—')}\n"
           f"{icon} {'Самовывоз' if dtype=='selfpick' else 'Курьер'}\n"
           f"💳 {PAY_LABELS.get(method,method)}\n💰 {fmt(amount_som)} сом")
    role = s.get("role","warehouse")
    if hasattr(reply_to, "edit_message_text"):
        await reply_to.edit_message_text(msg, parse_mode="Markdown")
    else:
        await reply_to.reply_text(msg, parse_mode="Markdown", reply_markup=main_kb(role))

async def btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    data = q.data
    s = gs(uid)

    if data.startswith("role_"):
        role = data[5:]
        ss(uid, {"state": "enter_pin", "role": role})
        await q.edit_message_text(f"Роль: *{ROLES[role]['name']}*\n\nВведите PIN:", parse_mode="Markdown")
        return

    if data.startswith("inv_"):
        invoice = data[4:]
        goods = await sb_get("goods", f"?invoice_num=eq.{invoice}&status=eq.warehouse&order=created_at.asc")
        cm = {c["id"]: c for c in await sb_get("clients", "")}
        if not goods:
            await q.edit_message_text(f"📭 По накладной {invoice} нет товаров на складе")
            return
        msg = f"📋 *Накладная {invoice}*\n{len(goods)} позиций\n\n"
        for g in goods:
            c = cm.get(g.get("client_id"), {})
            msg += f"👤 {c.get('name','—')} | ⚖️ {g.get('weight_kg',0)} кг | 💰 {fmt(g.get('price_som',0))} сом\n"
        kb = [[InlineKeyboardButton(f"📤 Выдавать из {invoice}", callback_data=f"dinv_{invoice}")]]
        await q.edit_message_text(msg, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))
        return

    if data.startswith("dinv_"):
        invoice = data[5:]
        goods = await sb_get("goods", f"?invoice_num=eq.{invoice}&status=eq.warehouse&order=created_at.asc")
        cm = {c["id"]: c for c in await sb_get("clients", "")}
        if not goods:
            await q.edit_message_text("✅ Все товары из этой накладной выданы!")
            return
        await q.edit_message_text(f"👇 Клиенты накладной {invoice}:")
        for g in goods:
            c = cm.get(g.get("client_id"), {})
            kb = [[InlineKeyboardButton("📤 Выдать", callback_data=f"sg_{g['id']}")]]
            await context.bot.send_message(uid,
                f"👤 *{c.get('name','—')}* {c.get('phone','')}\n⚖️ {g.get('weight_kg',0)} кг | 💰 {fmt(g.get('price_som',0))} сом",
                parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))
        return

    if data.startswith("sg_"):
        goods_id = data[3:]
        goods = await sb_get("goods", f"?id=eq.{goods_id}")
        if not goods:
            await q.edit_message_text("❌ Товар не найден")
            return
        g = goods[0]
        cm = {c["id"]: c for c in await sb_get("clients", "")}
        c = cm.get(g.get("client_id"), {})
        ss(uid, {**s, "disp_goods_id": goods_id, "disp_goods": g, "disp_client": c})
        kb = [
            [InlineKeyboardButton("🚶 Самовывоз", callback_data=f"dt_self_{goods_id}")],
            [InlineKeyboardButton("🚐 Курьер",    callback_data=f"dt_courier_{goods_id}")],
        ]
        await q.edit_message_text(
            f"👤 *{c.get('name','—')}*\n💰 {fmt(g.get('price_som',0))} сом\n\nКак выдаётся?",
            parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))
        return

    if data.startswith("dt_"):
        parts = data.split("_", 2)
        dtype, goods_id = parts[1], parts[2]
        ss(uid, {**gs(uid), "disp_type": dtype, "disp_goods_id": goods_id, "state": "disp_amount"})
        g = gs(uid).get("disp_goods", {})
        await q.edit_message_text(
            f"💳 Метод оплаты?\n(По счёту: {fmt(g.get('price_som',0))} сом)",
            reply_markup=pay_inline())
        return

    if data.startswith("pm_"):
        method = data[3:]
        s = gs(uid)
        cur_state = s.get("state", "")
        if cur_state == "cashier_pay":
            ss(uid, {**s, "pay_method": method, "state": "cashier_amount"})
            currency = "$" if method == "cash_usd" else "сом"
            await q.edit_message_text(f"👤 {s.get('pay_client_name','')}\n💰 Введите сумму ({currency}):")
        else:
            ss(uid, {**s, "disp_pay_method": method})
            if method in ["debt", "dubai"]:
                await finish_dispatch(uid, context, q, method, 0)
            else:
                currency = "$" if method == "cash_usd" else "сом"
                ss(uid, {**gs(uid), "state": "disp_amount"})
                await q.edit_message_text(f"💰 Введите сумму ({currency}):\n(По счёту: {fmt(gs(uid).get('disp_goods',{}).get('price_som',0))} сом)")
        return

    if data.startswith("rcv_"):
        goods_id = data[4:]
        ok = await sb_patch("goods", f"?id=eq.{goods_id}", {"status": "warehouse"})
        await q.edit_message_text("✅ Груз принят на склад!" if ok else "❌ Ошибка")
        return

    if data.startswith("dlv_"):
        dispatch_id = data[4:]
        ss(uid, {**s, "state": "courier_dlv", "dlv_dispatch_id": dispatch_id})
        await q.edit_message_text("💳 Клиент оплатил?", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("💵 Наличные (сом)", callback_data=f"cp_cash_som_{dispatch_id}")],
            [InlineKeyboardButton("💵 Наличные ($)",   callback_data=f"cp_cash_usd_{dispatch_id}")],
            [InlineKeyboardButton("📱 DC",             callback_data=f"cp_dc_{dispatch_id}")],
            [InlineKeyboardButton("📱 Alif",           callback_data=f"cp_alif_{dispatch_id}")],
            [InlineKeyboardButton("❌ Не оплатил",     callback_data=f"cp_debt_{dispatch_id}")],
        ]))
        return

    if data.startswith("cp_"):
        rest = data[3:]
        parts = rest.rsplit("_", 1)
        method, dispatch_id = parts[0], parts[1]
        dispatches = await sb_get("dispatches", f"?id=eq.{dispatch_id}")
        if dispatches:
            d = dispatches[0]
            pay_status = "paid" if method != "debt" else "debt"
            await sb_patch("dispatches", f"?id=eq.{dispatch_id}", {"pay_status": pay_status})
            await sb_patch("goods", f"?id=eq.{d.get('goods_id')}", {"status": "delivered"})
            if method != "debt":
                await sb_post("payments", {
                    "client_id": d.get("client_id"),
                    "amount_som": d.get("total_som", 0),
                    "method": method,
                    "receiver": s.get("role", "courier"),
                    "note": "Получено при доставке",
                    "created_by": f"bot_{s.get('role','')}",
                })
        await q.edit_message_text(f"✅ Доставка подтверждена!\n💳 {PAY_LABELS.get(method,method)}")
        return

async def msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.message.text.strip()
    s = gs(uid)
    state = s.get("state", "")
    role = s.get("role", "")

    if state == "enter_pin":
        r = s.get("role")
        if text == ROLES[r]["pin"]:
            ss(uid, {"state": "main", "role": r})
            await update.message.reply_text(
                f"✅ Добро пожаловать, *{ROLES[r]['name']}*!",
                parse_mode="Markdown", reply_markup=main_kb(r))
        else:
            await update.message.reply_text("❌ Неверный PIN. Попробуйте /start")
        return

    if not role:
        await start(update, context)
        return

    if state == "disp_amount":
        try:
            method = s.get("disp_pay_method", "cash_som")
            rate = await get_rate()
            if method == "cash_usd":
                usd = float(text.replace(",",".").replace(" ",""))
                som = usd * rate
            else:
                som = float(text.replace(",",".").replace(" ",""))
                usd = 0
            await finish_dispatch(uid, context, update.message, method, som, usd)
        except:
            await update.message.reply_text("❌ Введите число:")
        return

    if state == "cashier_amount":
        try:
            amount = float(text.replace(",",".").replace(" ",""))
            method = s.get("pay_method","cash_som")
            rate = await get_rate()
            amount_som = amount * rate if method == "cash_usd" else amount
            await sb_post("payments", {
                "client_id": s.get("pay_client_id"),
                "amount_som": amount_som,
                "amount_usd": amount if method=="cash_usd" else None,
                "method": method,
                "receiver": "cashier",
                "note": "Принято через бот",
                "created_by": f"bot_{role}",
            })
            ss(uid, {**s, "state": "main"})
            await update.message.reply_text(
                f"✅ Принято!\n👤 {s.get('pay_client_name','')}\n💰 {fmt(amount_som)} сом",
                reply_markup=ca_kb())
        except:
            await update.message.reply_text("❌ Введите число:")
        return

    if state == "search":
        clients = await sb_get("clients", f"?name=ilike.*{text}*&limit=5")
        if not clients:
            await update.message.reply_text("❌ Не найден. Попробуйте снова:")
            return
        c = clients[0]
        search_for = s.get("search_for","info")
        if search_for == "cashier_pay":
            ss(uid, {**s, "state": "cashier_pay", "pay_client_id": c["id"], "pay_client_name": c["name"]})
            dispatches = await sb_get("dispatches", f"?client_id=eq.{c['id']}")
            payments = await sb_get("payments", f"?client_id=eq.{c['id']}")
            owed = sum(float(d.get("total_som",0)) for d in dispatches)
            paid = sum(float(p.get("amount_som",0)) for p in payments)
            debt = max(0, owed-paid)
            await update.message.reply_text(
                f"👤 *{c['name']}*\n📞 {c.get('phone','—')}\n💳 Долг: {fmt(debt)} сом\n\nМетод оплаты:",
                parse_mode="Markdown", reply_markup=pay_inline())
        else:
            goods = await sb_get("goods", f"?client_id=eq.{c['id']}&order=created_at.desc&limit=5")
            msg_text = f"👤 *{c['name']}*\n📞 {c.get('phone','—')}\n📍 {c.get('address','—')}\n\n"
            for g in goods:
                msg_text += f"📦 {g.get('description','')} — {g.get('status','')}\n💰 {fmt(g.get('price_som',0))} сом\n\n"
            ss(uid, {**s, "state": "main"})
            await update.message.reply_text(msg_text, parse_mode="Markdown", reply_markup=main_kb(role))
        return

    # WAREHOUSE
    if role == "warehouse":
        if text == "📋 По накладной":
            goods = await sb_get("goods", "?status=eq.warehouse&order=arrived_date.desc")
            invoices = {}
            for g in goods:
                inv = g.get("invoice_num") or g.get("arrived_date","?")
                if inv not in invoices:
                    invoices[inv] = {"count":0,"kg":0}
                invoices[inv]["count"] += 1
                invoices[inv]["kg"] += float(g.get("weight_kg") or 0)
            if not invoices:
                await update.message.reply_text("🏭 Склад пуст")
                return
            kb = []
            for inv, info in list(invoices.items())[:10]:
                kb.append([InlineKeyboardButton(
                    f"📋 {inv} — {info['count']} поз. ({fmt(info['kg'])} кг)",
                    callback_data=f"inv_{inv}")])
            await update.message.reply_text("📋 *Накладные на складе:*",
                parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))

        elif text == "📦 Все на складе":
            goods = await sb_get("goods", "?status=eq.warehouse&order=created_at.desc&limit=20")
            if not goods:
                await update.message.reply_text("🏭 Склад пуст"); return
            cm = {c["id"]: c for c in await sb_get("clients","")}
            msg_text = f"📦 *На складе: {len(goods)}*\n\n"
            for g in goods:
                c = cm.get(g.get("client_id"),{})
                inv = g.get("invoice_num","")
                msg_text += f"👤 {c.get('name','—')}{' | '+inv if inv else ''}\n⚖️ {g.get('weight_kg',0)} кг | 💰 {fmt(g.get('price_som',0))} сом\n\n"
            await update.message.reply_text(msg_text, parse_mode="Markdown")

        elif text == "📤 Выдать товар":
            goods = await sb_get("goods", "?status=eq.warehouse&order=arrived_date.desc&limit=15")
            if not goods:
                await update.message.reply_text("🏭 Нет товаров"); return
            cm = {c["id"]: c for c in await sb_get("clients","")}
            await update.message.reply_text("👇 Выберите товар:")
            for g in goods:
                c = cm.get(g.get("client_id"),{})
                inv = g.get("invoice_num","")
                kb = [[InlineKeyboardButton("📤 Выдать", callback_data=f"sg_{g['id']}")]]
                await update.message.reply_text(
                    f"👤 *{c.get('name','—')}*{' | '+inv if inv else ''}\n⚖️ {g.get('weight_kg',0)} кг | 💰 {fmt(g.get('price_som',0))} сом",
                    parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))

        elif text == "✅ Принять груз":
            goods = await sb_get("goods", "?status=eq.expected&order=arrived_date.asc&limit=10")
            if not goods:
                await update.message.reply_text("✅ Нет ожидаемых грузов"); return
            cm = {c["id"]: c for c in await sb_get("clients","")}
            for g in goods:
                c = cm.get(g.get("client_id"),{})
                inv = g.get("invoice_num","")
                kb = [[InlineKeyboardButton("✅ Принять", callback_data=f"rcv_{g['id']}")]]
                await update.message.reply_text(
                    f"👤 *{c.get('name','—')}*{' | '+inv if inv else ''}\n⚖️ {g.get('weight_kg',0)} кг",
                    parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))

        elif text == "📊 Остатки склада":
            goods = await sb_get("goods", "?status=eq.warehouse")
            total_kg = sum(float(g.get("weight_kg",0)) for g in goods)
            total_som = sum(float(g.get("price_som",0)) for g in goods)
            await update.message.reply_text(
                f"📊 *Остатки склада*\n📦 Позиций: *{len(goods)}*\n⚖️ Вес: *{fmt(total_kg)} кг*\n💰 Сумма: *{fmt(total_som)} сом*",
                parse_mode="Markdown")

        elif text == "🔍 Найти клиента":
            ss(uid, {**s, "state": "search", "search_for": "info"})
            await update.message.reply_text("Введите имя клиента:")

    # COURIER
    elif role.startswith("courier"):
        if text == "🚐 Мои доставки":
            dispatches = await sb_get("dispatches", "?pay_status=eq.courier&order=created_at.desc&limit=20")
            if not dispatches:
                await update.message.reply_text("✅ Нет активных доставок"); return
            cm = {c["id"]: c for c in await sb_get("clients","")}
            msg_text = f"🚐 *Доставок: {len(dispatches)}*\n\n"
            total = 0
            for d in dispatches:
                c = cm.get(d.get("client_id"),{})
                som = float(d.get("total_som",0))
                total += som
                msg_text += f"👤 {c.get('name','—')}\n📍 {c.get('address','—')}\n💰 {fmt(som)} сом\n\n"
            msg_text += f"💰 *Итого: {fmt(total)} сом*"
            await update.message.reply_text(msg_text, parse_mode="Markdown")

        elif text == "✅ Доставлено":
            dispatches = await sb_get("dispatches", "?pay_status=eq.courier&order=created_at.desc&limit=10")
            if not dispatches:
                await update.message.reply_text("✅ Нет активных доставок"); return
            cm = {c["id"]: c for c in await sb_get("clients","")}
            for d in dispatches:
                c = cm.get(d.get("client_id"),{})
                kb = [[InlineKeyboardButton(f"✅ Доставлен", callback_data=f"dlv_{d['id']}")]]
                await update.message.reply_text(
                    f"👤 *{c.get('name','—')}*\n📍 {c.get('address','—')}\n💰 {fmt(d.get('total_som',0))} сом",
                    parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))

        elif text == "💰 Сдать деньги":
            dispatches = await sb_get("dispatches", "?pay_status=eq.paid&order=created_at.desc&limit=100")
            total = sum(float(d.get("total_som",0)) for d in dispatches)
            await update.message.reply_text(f"💰 *К сдаче: {fmt(total)} сом*\nСообщите кассиру.", parse_mode="Markdown")

        elif text == "🔍 Найти клиента":
            ss(uid, {**s, "state": "search", "search_for": "info"})
            await update.message.reply_text("Введите имя клиента:")

    # CASHIER
    elif role == "cashier":
        if text == "💰 Принять оплату":
            ss(uid, {**s, "state": "search", "search_for": "cashier_pay"})
            await update.message.reply_text("Введите имя клиента:")

        elif text == "👥 Должники":
            clients = await sb_get("clients","")
            dispatches = await sb_get("dispatches","")
            payments = await sb_get("payments","")
            debtors = []
            for c in clients:
                owed = sum(float(d.get("total_som",0)) for d in dispatches if d.get("client_id")==c["id"])
                paid_sum = sum(float(p.get("amount_som",0)) for p in payments if p.get("client_id")==c["id"])
                if owed - paid_sum > 0:
                    debtors.append((c["name"], c.get("phone",""), owed-paid_sum))
            if not debtors:
                await update.message.reply_text("✅ Должников нет!"); return
            debtors.sort(key=lambda x: x[2], reverse=True)
            msg_text = f"⚠️ *Должники: {len(debtors)}*\n\n"
            total = 0
            for name,phone,debt in debtors[:15]:
                msg_text += f"👤 {name} {phone}\n💳 {fmt(debt)} сом\n\n"
                total += debt
            msg_text += f"*Итого: {fmt(total)} сом*"
            await update.message.reply_text(msg_text, parse_mode="Markdown")

        elif text == "📋 Платежи":
            payments = await sb_get("payments","?order=created_at.desc&limit=10")
            cm = {c["id"]: c for c in await sb_get("clients","")}
            if not payments:
                await update.message.reply_text("Платежей нет"); return
            msg_text = "📋 *Последние платежи:*\n\n"
            for p in payments:
                c = cm.get(p.get("client_id"),{})
                msg_text += f"👤 {c.get('name','—')} — {fmt(p.get('amount_som',0))} сом ({PAY_LABELS.get(p.get('method',''),'—')})\n"
            await update.message.reply_text(msg_text, parse_mode="Markdown")

        elif text == "💱 Курс":
            rate = await get_rate()
            await update.message.reply_text(f"💱 *1$ = {rate} сом*", parse_mode="Markdown")

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(btn))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, msg))
    print("✅ Cargo Emomali Bot started!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
