#!/usr/bin/env python3
"""xKassa-style Telegram bot MVP. Python standard library only."""
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_FILE = DATA_DIR / "database.json"

try:
    import config
    BOT_TOKEN = getattr(config, "BOT_TOKEN", "")
    ADMIN_IDS = set(int(x) for x in getattr(config, "ADMIN_IDS", []) if str(x).isdigit())
    PROMO_CODE = getattr(config, "PROMO_CODE", "XKASSAKG")
    BANK_URLS = getattr(config, "BANK_URLS", {})
except Exception:
    BOT_TOKEN = os.getenv("BOT_TOKEN", "")
    ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
    PROMO_CODE = os.getenv("PROMO_CODE", "XKASSAKG")
    BANK_URLS = {}

API = "https://api.telegram.org/bot" + BOT_TOKEN + "/"
LOCK = Lock()
STATES = {}
BANKS = ["Элкарт", "Мбанк", "Демир Банк", "Бакай24", "МегаПей", "О Деньги!", "Баланс KG", "ОптимаBank"]


def load_db():
    if not DB_FILE.exists():
        return {"users": {}, "deposits": {}, "withdrawals": {}, "next_id": 1}
    try:
        return json.loads(DB_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"users": {}, "deposits": {}, "withdrawals": {}, "next_id": 1}


def save_db(db):
    tmp = DB_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(DB_FILE)


def api(method, data=None, files=None):
    if not BOT_TOKEN:
        raise RuntimeError("Укажи BOT_TOKEN в config.py")
    data = data or {}
    if files:
        boundary = "----xkassaBoundary7MA4YWxkTrZu0gW"
        chunks = []
        for key, value in data.items():
            chunks.append(("--" + boundary + "\r\n").encode())
            chunks.append(('Content-Disposition: form-data; name="%s"\r\n\r\n' % key).encode())
            chunks.append(str(value).encode())
            chunks.append(b"\r\n")
        for key, item in files.items():
            filename, payload, mime = item
            chunks.append(("--" + boundary + "\r\n").encode())
            chunks.append(('Content-Disposition: form-data; name="%s"; filename="%s"\r\n' % (key, filename)).encode())
            chunks.append(("Content-Type: %s\r\n\r\n" % mime).encode())
            chunks.append(payload)
            chunks.append(b"\r\n")
        chunks.append(("--" + boundary + "--\r\n").encode())
        req = urllib.request.Request(API + method, data=b"".join(chunks),
                                     headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    else:
        payload = urllib.parse.urlencode({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                                          for k, v in data.items()}).encode()
        req = urllib.request.Request(API + method, data=payload)
    with urllib.request.urlopen(req, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result.get("result")


def send(chat_id, text, keyboard=None):
    args = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = {"inline_keyboard": keyboard}
    return api("sendMessage", args)


def edit(chat_id, message_id, text, keyboard=None):
    args = {"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML"}
    if keyboard is not None:
        args["reply_markup"] = {"inline_keyboard": keyboard}
    try:
        return api("editMessageText", args)
    except Exception as exc:
        if "message is not modified" not in str(exc):
            raise


def answer_callback(callback_id, text=""):
    try:
        api("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})
    except Exception:
        pass


def main_keyboard():
    return [
        [{"text": "🎟️ Билеттериңиз", "callback_data": "tickets"}],
        [{"text": "➕ Толтуруу", "callback_data": "deposit"},
         {"text": "🗳️ Чыгаруу", "callback_data": "withdraw"}],
    ]


def back_keyboard():
    return [[{"text": "❌ Артка", "callback_data": "home"}]]


def bank_keyboard():
    rows = []
    for i in range(0, len(BANKS), 2):
        rows.append([{"text": BANKS[i], "callback_data": "bank:" + BANKS[i]}] +
                    ([{"text": BANKS[i + 1], "callback_data": "bank:" + BANKS[i + 1]}] if i + 1 < len(BANKS) else []))
    rows.append([{"text": "❌ Артка", "callback_data": "home"}])
    return rows


def user_record(db, user):
    uid = str(user["id"])
    if uid not in db["users"]:
        db["users"][uid] = {"balance": 0, "tickets": [], "name": user.get("first_name", "дос"),
                            "username": user.get("username", "")}
    else:
        db["users"][uid]["name"] = user.get("first_name", db["users"][uid].get("name", "дос"))
        db["users"][uid]["username"] = user.get("username", db["users"][uid].get("username", ""))
    return db["users"][uid]


def home_text(user, record):
    name = record.get("name") or user.get("first_name") or "дос"
    return ("Салам, %s!\n\n<b>xKassa</b> – сенин ишенимдүү акча сервисиң! 💸\n"
            "Промокод: <code>%s</code>\n\nБаланс: <b>%s</b> сом\nКеректүү бөлүмдү тандаңыз."
            % (name, PROMO_CODE, record.get("balance", 0)))


def show_home(chat_id, user, message_id=None):
    db = load_db()
    record = user_record(db, user)
    save_db(db)
    text = home_text(user, record)
    if message_id:
        edit(chat_id, message_id, text, main_keyboard())
    else:
        send(chat_id, text, main_keyboard())


def new_request(db, kind, uid, amount):
    request_id = str(db["next_id"])
    db["next_id"] += 1
    bucket = "deposits" if kind == "deposit" else "withdrawals"
    db[bucket][request_id] = {"user_id": uid, "amount": amount, "status": "pending", "created": int(time.time())}
    return request_id


def admin_notify(text, request_id, kind):
    keyboard = [[{"text": "✅ Одобрить", "callback_data": "admin:approve:%s:%s" % (kind, request_id)},
                 {"text": "❌ Отклонить", "callback_data": "admin:reject:%s:%s" % (kind, request_id)}]]
    for admin_id in ADMIN_IDS:
        try:
            send(admin_id, text, keyboard)
        except Exception:
            pass


def process_amount(chat_id, user, amount_text, kind):
    try:
        amount = int(amount_text.replace(" ", ""))
        if amount <= 0 or amount > 10000000:
            raise ValueError()
    except ValueError:
        send(chat_id, "Введите целое число больше нуля.", back_keyboard())
        return
    uid = str(user["id"])
    db = load_db()
    record = user_record(db, user)
    if kind == "withdraw":
        if amount > record.get("balance", 0):
            send(chat_id, "Недостаточно средств на балансе. Ваш баланс: %s сом." % record.get("balance", 0), back_keyboard())
            return
        record["balance"] -= amount
    request_id = new_request(db, kind, uid, amount)
    save_db(db)
    label = "Пополнение" if kind == "deposit" else "Вывод"
    if kind == "deposit":
        STATES[uid] = "receipt:" + request_id
        caption = ("Заявка на пополнение <b>#%s</b> на сумму <b>%s сом</b> создана.\n"
                   "Выберите банк, оплатите и отправьте сюда фото или файл чека." % (request_id, amount))
        qr_path = ROOT / "assets" / "payment_qr.png"
        if qr_path.exists():
            with qr_path.open("rb") as image_file:
                api("sendPhoto", {"chat_id": chat_id, "caption": caption},
                    {"photo": ("payment_qr.png", image_file.read(), "image/png")})
            send(chat_id, "Выберите банк для оплаты:", bank_keyboard())
        else:
            send(chat_id, caption + "\n\nQR-код появится после добавления файла assets/payment_qr.png.", bank_keyboard())
    else:
        STATES.pop(uid, None)
        send(chat_id, "%s на сумму <b>%s сом</b> оформлено. Номер заявки: <code>#%s</code>.\n\nЗаявка отправлена администратору." %
             (label, amount, request_id), back_keyboard())
        admin_notify("%s #%s\nПользователь: %s\nСумма: %s сом" %
                     (label, request_id, uid, amount), request_id, kind)


def handle_message(message):
    user = message.get("from", {})
    chat_id = message["chat"]["id"]
    uid = str(user.get("id"))
    text = (message.get("text") or "").strip()
    if text.startswith("/start"):
        STATES.pop(uid, None)
        show_home(chat_id, user)
        return
    if text.startswith("/cancel"):
        STATES.pop(uid, None)
        show_home(chat_id, user)
        return
    state = STATES.get(uid)
    if state == "deposit_amount":
        process_amount(chat_id, user, text, "deposit")
        return
    if state == "withdraw_amount":
        process_amount(chat_id, user, text, "withdraw")
        return
    if state and state.startswith("receipt:"):
        request_id = state.split(":", 1)[1]
        db = load_db()
        request = db["deposits"].get(request_id)
        if not request or request["user_id"] != uid:
            STATES.pop(uid, None)
            send(chat_id, "Заявка не найдена. Нажмите /start.")
            return
        photo = message.get("photo", [])
        document = message.get("document")
        file_id = photo[-1]["file_id"] if photo else (document or {}).get("file_id")
        if not file_id:
            send(chat_id, "Пожалуйста, отправьте чек фотографией или файлом.")
            return
        request["receipt_file_id"] = file_id
        request["receipt_type"] = "photo" if photo else "document"
        save_db(db)
        STATES.pop(uid, None)
        send(chat_id, "✅ Чек получен. Заявка отправлена на проверку.", back_keyboard())
        for admin_id in ADMIN_IDS:
            try:
                if photo:
                    api("sendPhoto", {"chat_id": admin_id, "photo": file_id, "caption": "Чек по заявке #%s" % request_id})
                else:
                    api("sendDocument", {"chat_id": admin_id, "document": file_id, "caption": "Чек по заявке #%s" % request_id})
                send(admin_id, "Проверка пополнения #%s на %s сом" % (request_id, request["amount"]),
                     [[{"text": "✅ Одобрить", "callback_data": "admin:approve:deposit:%s" % request_id},
                       {"text": "❌ Отклонить", "callback_data": "admin:reject:deposit:%s" % request_id}]])
            except Exception:
                pass
        return
    send(chat_id, "Используйте меню. Нажмите /start.", main_keyboard())


def handle_callback(query):
    data = query.get("data", "")
    message = query.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    message_id = message.get("message_id")
    user = query.get("from", {})
    uid = str(user.get("id"))
    answer_callback(query["id"])
    if data == "home":
        show_home(chat_id, user, message_id)
    elif data == "deposit":
        STATES[uid] = "deposit_amount"
        edit(chat_id, message_id, "➕ <b>Пополнение баланса</b>\n\nВведите сумму в сомах:", back_keyboard())
    elif data == "withdraw":
        STATES[uid] = "withdraw_amount"
        edit(chat_id, message_id, "🗳️ <b>Вывод средств</b>\n\nВведите сумму в сомах:", back_keyboard())
    elif data == "tickets":
        db = load_db()
        record = user_record(db, user)
        save_db(db)
        tickets = record.get("tickets", [])
        body = "\n".join("• " + str(x) for x in tickets) if tickets else "Пока билетов нет."
        edit(chat_id, message_id, "🎟️ <b>Билеттериңиз</b>\n\n" + body, back_keyboard())
    elif data.startswith("bank:"):
        bank = data.split(":", 1)[1]
        url = BANK_URLS.get(bank)
        if url:
            edit(chat_id, message_id, "Вы выбрали <b>%s</b>. После оплаты вернитесь сюда и отправьте фото или файл чека." % bank,
                 [[{"text": "Открыть банк", "url": url}],
                  [{"text": "Я оплатил — отправить чек", "callback_data": "receipthelp"}],
                  [{"text": "❌ Артка", "callback_data": "home"}]])
        else:
            answer_callback(query["id"], "Для этого банка пока не задана официальная ссылка.")
    elif data == "receipthelp":
        send(chat_id, "Отправьте фото или PDF/файл чека ответным сообщением. Заявка будет передана администратору на проверку.", back_keyboard())
    elif data.startswith("admin:"):
        parts = data.split(":")
        if len(parts) != 4 or int(user.get("id", 0)) not in ADMIN_IDS:
            return
        action, kind, request_id = parts[1], parts[2], parts[3]
        db = load_db()
        bucket = "deposits" if kind == "deposit" else "withdrawals"
        request = db[bucket].get(request_id)
        if not request or request.get("status") != "pending":
            answer_callback(query["id"], "Заявка уже обработана или не найдена.")
            return
        request["status"] = "approved" if action == "approve" else "rejected"
        target = request["user_id"]
        if action == "approve" and kind == "deposit":
            db["users"].setdefault(target, {"balance": 0, "tickets": [], "name": "Пользователь"})["balance"] += request["amount"]
        if action == "reject" and kind == "withdraw":
            db["users"].setdefault(target, {"balance": 0, "tickets": [], "name": "Пользователь"})["balance"] += request["amount"]
        save_db(db)
        status = "одобрена" if action == "approve" else "отклонена"
        edit(chat_id, message_id, "Заявка #%s %s." % (request_id, status), [])
        try:
            send(int(target), "Ваша заявка #%s %s." % (request_id, status))
        except Exception:
            pass


def main():
    if not BOT_TOKEN or BOT_TOKEN == "PASTE_BOT_TOKEN_HERE":
        print("ОШИБКА: добавьте токен бота в config.py. См. README.md")
        return
    print("xKassa MVP запущен. Остановка: Ctrl+C")
    offset = None
    while True:
        try:
            updates = api("getUpdates", {"timeout": 50, "offset": offset, "allowed_updates": ["message", "callback_query"]})
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    if "message" in update:
                        handle_message(update["message"])
                    elif "callback_query" in update:
                        handle_callback(update["callback_query"])
                except Exception as exc:
                    print("Ошибка обработки обновления:", exc)
        except KeyboardInterrupt:
            print("Бот остановлен.")
            break
        except Exception as exc:
            print("Ошибка соединения:", exc)
            time.sleep(3)


if __name__ == "__main__":
    main()
