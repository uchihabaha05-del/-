# -*- coding: utf-8 -*-
# xKassa — one-file Telegram worker for Railway 24/7
# Runtime dependencies: Python standard library ONLY.
# No aiogram, telebot, requests or qrcode are required.

import base64
import hashlib
import json
import os
import pickle
import time
import urllib.request
import urllib.parse
from pathlib import Path

# ============================================================
# SETTINGS
# ============================================================
TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN_ID = 1894578855

ACCOUNT_NAME = "BAKTIYAR YRYSBAEV"
ACCOUNT_NUMBER = "1180000365361016"

BOT_DESCRIPTION = (
    "📲 xKassa – ваш надёжный помощник по обработке "
    "переводов и расчётных операций.\n\n"
    "💰 Всё без комиссии – 0%!\n"
    "⏳ Быстро, удобно и круглосуточно 24/7.\n\n"
    "❗Платформа предоставляет только техническую "
    "поддержку переводов и расчётов, в рамках "
    "доступных сервисов."
)


MIN_AMOUNT = 500
MAX_AMOUNT = 500000

API = "https://api.telegram.org/bot" + TOKEN + "/"

# Railway Volume: set DATA_DIR=/data and mount a persistent volume there.
DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))
STATE_FILE = DATA_DIR / "bot_state.pkl"


def load_state():
    global USERS, TOPUPS, WITHDRAWS
    global NEXT_TOPUP_ID, NEXT_WITHDRAW_ID
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if STATE_FILE.exists():
            with STATE_FILE.open("rb") as file:
                state = pickle.load(file)
            USERS = state.get("users", {})
            TOPUPS = state.get("topups", {})
            WITHDRAWS = state.get("withdraws", {})
            NEXT_TOPUP_ID = state.get("next_topup_id", 1)
            NEXT_WITHDRAW_ID = state.get("next_withdraw_id", 1)
            print("STATE LOADED:", len(USERS), "users")
    except Exception as error:
        print("STATE LOAD ERROR:", repr(error))
        raise


def save_state():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    state = {
        "users": USERS,
        "topups": TOPUPS,
        "withdraws": WITHDRAWS,
        "next_topup_id": NEXT_TOPUP_ID,
        "next_withdraw_id": NEXT_WITHDRAW_ID,
    }
    temporary = STATE_FILE.with_suffix(".tmp")
    with temporary.open("wb") as file:
        pickle.dump(state, file, protocol=pickle.HIGHEST_PROTOCOL)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, STATE_FILE)

# Original QR is embedded in the file.
# The bank buttons additionally receive a NEW dynamic payment link
# for the amount entered by the user.
STATIC_QR_B64 = """iVBORw0KGgoAAAANSUhEUgAAAYgAAAGIAQAAAABzOEqLAAAC9UlEQVR4nO2by27sMAxDDy/m/3+Zd6GHk+66iJuxPUDbeRGVI9gUKUXml49/vwUcxEEcxEEcxIKID4DiuZEBWZaFQWCRvwBPimpfxAeI64yQkYl0mHgen9U3JkW1LyLygeqKO54JZMsan+Tfl65jUYTBCNtYAmNc59mfRbUR4nN9YeHKiOx+c3pU2yOcV99S07sA0QRS+Xn1Or4eEfujMuDgD+WeCEKXR44mRbUv4gNF1EBXuI5UEBXw7RvvXMdSiNwNsSGSP+I1WQELJM2NamOEhEJrOJMQhW4we2THPvpjEsIgJCyEyDI3Si34IQpfvI51EAYbrptCUV9RPKI7YkZUuyLCrQrqTprI7BhJdlDLOa+eR2S9myQRSVBXVcXr8Th+yfOIrneNLF+USOyYK3Xo+LtzEEHlZbLjcE10c64knf0xC2GwUnw4TN3aHMnypQ/fvY5VEEKpL1TOulE1oeQug6dGtTEia1tVX1DIHhod4NRXE88rN4WHBPHFZlf0Q47+mIFIko7KyiUyyuctjk9ZeM6rxxGVj9GujcZ5Ge8jYTr6YwIiL3f6IVlMtcVLDzb0F1+6jlUQuqYg90NLwZ4Aoo6vSVFtjrCx1Q5VpCYsrG5EtVR/8ToWQJR/RfcFlfzRWqScrdM/n4WI8yr0+fWASuLwRYW8eh0LIJo/PN4Q44eqeZNj3rqOpRBts1+mfYadmIJkelT7ImoMLmesXJuCaJsHrZz5q3l8Prp/7nL3MimanfV5Ue2OSO2RLlWq8255mPxwclQ7Imp+N0dLhjlS2rymT6ZGtS8i+7UudySnSYBsQ6nq4HJM3rmOVRDDL6HpotzElCF9g46OPn8ccbs/CqoDoi54RzMqE/LOdayC+HF/lIf6yBkHij18zqu/QNTsj6vMVdRWfRPCl6zjSxG3+6NyW6QCkWtT1HzitKi2R6QyDxlYo+yq251lHLMOc6PaEHG/P4r0slzHVhZXSTCnvnocMXzC5/7HQRzEQRzEQayH+A9rZ4UhDShXNQAAAABJRU5ErkJggg=="""

# Your original DemirBank payment fragment.
BASE_PAYLOAD = (
    "00020101021132590015qr.demirbank.kg010470011016"
    "11800003653610161202111302125204482953034175909"
    "DEMIRBANK6304358D"
)

USERS = {}
TOPUPS = {}
WITHDRAWS = {}

NEXT_TOPUP_ID = 1
NEXT_WITHDRAW_ID = 1


# ============================================================
# TELEGRAM API
# ============================================================
def set_bot_description():
    # This is Telegram's native "What can this bot do?" description.
    # It appears before /start and remains at the top of the chat,
    # exactly like the description card in the user's screenshot.
    api(
        "setMyDescription",
        {
            "description": BOT_DESCRIPTION
        }
    )


def api(method, data=None, timeout=60):
    try:
        body = urllib.parse.urlencode(data or {}).encode("utf-8")
        req = urllib.request.Request(API + method, data=body)
        raw = urllib.request.urlopen(req, timeout=timeout)
        result = json.loads(raw.read().decode("utf-8"))

        if not result.get("ok"):
            print("API ERROR:", method, result.get("description"))

        return result

    except Exception as e:
        print("API ERROR:", method, repr(e))
        return None


def send(chat_id, text, markup=None):
    data = {
        "chat_id": chat_id,
        "text": text
    }

    if markup:
        data["reply_markup"] = json.dumps(
            markup,
            ensure_ascii=False
        )

    return api("sendMessage", data)


def edit(chat_id, message_id, text, markup=None):
    data = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text
    }

    if markup:
        data["reply_markup"] = json.dumps(
            markup,
            ensure_ascii=False
        )

    return api("editMessageText", data)


def delete(chat_id, message_id):
    return api(
        "deleteMessage",
        {
            "chat_id": chat_id,
            "message_id": message_id
        }
    )


def answer(callback_id, text=""):
    data = {
        "callback_query_id": callback_id
    }

    if text:
        data["text"] = text

    return api("answerCallbackQuery", data)


def copy_message(to_chat, from_chat, message_id):
    return api(
        "copyMessage",
        {
            "chat_id": to_chat,
            "from_chat_id": from_chat,
            "message_id": message_id
        }
    )


# ============================================================
# INLINE KEYBOARDS
# ============================================================
def kb(rows):
    return {
        "inline_keyboard": rows
    }


def menu_kb():
    return kb([
        [
            {
                "text": "➕ Толтуруу",
                "callback_data": "topup"
            },
            {
                "text": "🗳️ Чыгаруу",
                "callback_data": "withdraw"
            }
        ],
        [
            {
                "text": "🎟️ Билеттер",
                "callback_data": "tickets"
            },
            {
                "text": "📚 Инструкции",
                "callback_data": "instructions"
            }
        ]
    ])


def back_kb():
    return kb([
        [
            {
                "text": "🔙 Назад",
                "callback_data": "menu"
            },
            {
                "text": "❌ Артка",
                "callback_data": "menu"
            }
        ]
    ])


# ============================================================
# QR FILE
# ============================================================
def get_qr_file():
    path = (
        Path(__file__).resolve().parent
        / ".xkassa_qr.png"
    )

    if not path.exists():
        path.write_bytes(
            base64.b64decode(STATIC_QR_B64)
        )

    return str(path)


# ============================================================
# SEND PHOTO — PURE PYTHON MULTIPART
# ============================================================
def send_photo(chat_id, file_path, caption, markup=None):
    boundary = (
        "----xKassaBoundary"
        + str(int(time.time() * 1000))
    )

    body = bytearray()

    fields = {
        "chat_id": str(chat_id),
        "caption": caption
    }

    if markup:
        fields["reply_markup"] = json.dumps(
            markup,
            ensure_ascii=False,
            separators=(",", ":")
        )

    for name, value in fields.items():
        body.extend(
            ("--" + boundary + "\r\n").encode()
        )
        body.extend(
            (
                'Content-Disposition: form-data; '
                'name="' + name + '"\r\n\r\n'
            ).encode()
        )
        body.extend(
            str(value).encode("utf-8")
        )
        body.extend(b"\r\n")

    try:
        with open(file_path, "rb") as f:
            image = f.read()
    except Exception as e:
        print("QR FILE ERROR:", repr(e))
        return None

    body.extend(
        ("--" + boundary + "\r\n").encode()
    )
    body.extend(
        b'Content-Disposition: form-data; '
        b'name="photo"; filename="qr.png"\r\n'
    )
    body.extend(
        b"Content-Type: image/png\r\n\r\n"
    )
    body.extend(image)
    body.extend(b"\r\n")
    body.extend(
        ("--" + boundary + "--\r\n").encode()
    )

    req = urllib.request.Request(
        API + "sendPhoto",
        data=bytes(body),
        headers={
            "Content-Type":
                "multipart/form-data; boundary="
                + boundary
        }
    )

    try:
        raw = urllib.request.urlopen(
            req,
            timeout=60
        ).read().decode("utf-8")

        result = json.loads(raw)

        if not result.get("ok"):
            print(
                "sendPhoto ERROR:",
                result.get("description")
            )

        return result

    except Exception as e:
        print(
            "sendPhoto HTTP ERROR:",
            repr(e)
        )
        return None


# ============================================================
# QR / ELQR PAYLOAD
# ============================================================
def tlv(tag, value):
    value = str(value)
    return (
        tag
        + f"{len(value):02d}"
        + value
    )


def parse_tlv(data):
    fields = []
    pos = 0

    while pos + 4 <= len(data):
        tag = data[pos:pos + 2]

        try:
            length = int(
                data[pos + 2:pos + 4]
            )
        except ValueError:
            break

        end = pos + 4 + length

        if end > len(data):
            break

        fields.append(
            (
                tag,
                data[pos + 4:end]
            )
        )

        pos = end

    return fields


def build_dynamic_payload(amount):
    """
    Creates a dynamic ELQR-style payment fragment.

    01 = 12:
        dynamic payment details.

    Inside field 32:
        12 = 12 -> payer cannot change amount.
        13 = 12 -> payer ID cannot be changed.

    54:
        amount in tyiyn.

    63:
        SHA-256 checksum, last four characters.

    This follows the NBKR QR specification structure.
    """
    root = parse_tlv(
        BASE_PAYLOAD[:-8]
        if BASE_PAYLOAD.endswith("6304358D")
        else BASE_PAYLOAD
    )

    output = []

    for tag, value in root:
        if tag == "01":
            value = "12"

        elif tag == "32":
            nested = []

            for subtag, subvalue in parse_tlv(value):
                if subtag == "12":
                    subvalue = "12"

                elif subtag == "13":
                    subvalue = "12"

                nested.append(
                    tlv(
                        subtag,
                        subvalue
                    )
                )

            value = "".join(nested)

        output.append(
            tlv(tag, value)
        )

    amount_tyiyn = str(
        int(amount) * 100
    )

    result = ""

    for field in output:
        # Put amount immediately before supplier name.
        if field.startswith("59"):
            result += tlv(
                "54",
                amount_tyiyn
            )

        result += field

    # Field 63 itself is included in the checksum input as "6304".
    checksum_source = result + "6304"

    digest = hashlib.sha256(
        checksum_source.encode("utf-8")
    ).hexdigest()

    checksum = digest[-4:].upper()

    return (
        result
        + "6304"
        + checksum
    )


def make_bank_links(amount):
    payload = build_dynamic_payload(
        amount
    )

    return {
        "elcart":
            "https://pay.payqr.kg/#"
            + payload,

        "mbank":
            "https://app.mbank.kg/qr/#"
            + payload,

        "demir":
            "https://retail.demirbank.kg/qr/#"
            + payload,

        "bakai":
            "https://bakai24.app/qr/#"
            + payload,

        "megapay":
            "https://megapay.kg/get/qr/#"
            + payload,

        "odengi":
            "https://api.dengi.o.kg/qr/#"
            + payload,

        "balance":
            "https://balance.kg/qr/#"
            + payload,

        "optima":
            "https://optimabank.kg/index.php?lang=ru#"
            + payload
    }


def bank_keyboard(amount):
    links = make_bank_links(
        amount
    )

    return kb([
        [
            {
                "text": "Элкарт",
                "url": links["elcart"]
            },
            {
                "text": "MБанк",
                "url": links["mbank"]
            }
        ],
        [
            {
                "text": "Демир Банк",
                "url": links["demir"]
            },
            {
                "text": "Бакай24",
                "url": links["bakai"]
            }
        ],
        [
            {
                "text": "МегаПей",
                "url": links["megapay"]
            },
            {
                "text": "О Деньги!",
                "url": links["odengi"]
            }
        ],
        [
            {
                "text": "Баланс KG",
                "url": links["balance"]
            },
            {
                "text": "ОптимаBank",
                "url": links["optima"]
            }
        ],
        [
            {
                "text": "❌ Артка",
                "callback_data": "menu"
            }
        ]
    ])


# ============================================================
# USER DATA
# ============================================================
def ensure_user(message):
    chat = message["chat"]["id"]
    sender = message.get(
        "from",
        {}
    )

    if chat not in USERS:
        USERS[chat] = {
            "chat_id": chat,
            "username":
                sender.get("username"),
            "first_name":
                sender.get("first_name", ""),
            "state": "menu",
            "account_id": None,
            "wallet": None,
            "withdraw_method": None,
            "balance": 0
        }

    else:
        USERS[chat]["username"] = (
            sender.get(
                "username",
                USERS[chat].get(
                    "username"
                )
            )
        )

        USERS[chat]["first_name"] = (
            sender.get(
                "first_name",
                USERS[chat].get(
                    "first_name",
                    ""
                )
            )
        )

    return USERS[chat]


# ============================================================
# TEXT
# ============================================================
def info_text(centered=False):
    """
    Визуальное центрирование делается пустыми строками.
    Telegram сам управляет датой "Сегодня"/"Вчера".
    """
    content = (
        "What can this bot do?\n\n"
        "📲 xKassa — ваш надёжный\n"
        "помощник по обработке переводов\n"
        "и расчётных операций.\n\n"
        "💰 Всё без комиссии – 0%!\n"
        "⏳ Быстро, удобно и круглосуточно\n"
        "24/7.\n\n"
        "❗Платформа предоставляет\n"
        "только техническую поддержку\n"
        "переводов и расчётов, в рамках\n"
        "доступных сервисов."
    )
    return ("\n\n\n" + content + "\n\n\n") if centered else content



def main_text(user):
    # Показываем именно Telegram username пользователя.
    # Например: @baktiyar123
    username = user.get("username")

    if username:
        name = "@" + username
    else:
        # Если username у пользователя не установлен,
        # используем его имя как запасной вариант.
        name = (
            user.get("first_name")
            or "пользователь"
        )

    return (
        f"Привет, {name}\n\n"
        "📥 Пополнение: 0%\n"
        "📤 Вывод: 0%\n"
        "🕐 Работаем 24/7\n\n"
        "💯 Промокод: XKASSAKG\n"
        "👨‍💻 Поддержка: "
        "@xkassasupport_bot @xkassa"
    )




# ============================================================
# START
# ============================================================
def start(message):
    user = ensure_user(message)
    chat = message["chat"]["id"]

    user["state"] = "menu"

    # The "What can this bot do?" text is NOT sent as a chat message.
    # Telegram displays it using the bot's native description.
    # This keeps it above the Telegram date separator and /start.
    send(
        chat,
        main_text(user),
        menu_kb()
    )


# ============================================================
# TOPUP
# ============================================================
def show_topup(chat, message_id):
    USERS[chat]["state"] = (
        "topup_method"
    )

    edit(
        chat,
        message_id,
        "Выберите метод пополнения",
        kb([
            [
                {
                    "text": "(QR) Любой Банк",
                    "callback_data": "topup_qr"
                }
            ],
            [
                {
                    "text": "❌ Артка",
                    "callback_data": "menu"
                }
            ]
        ])
    )


def ask_topup_id(chat, message_id):
    user = USERS[chat]
    user["state"] = "topup_id"

    rows = []

    if user.get("account_id"):
        rows.append([
            {
                "text":
                    str(user["account_id"]),
                "callback_data":
                    "saved_topup_id"
            }
        ])

    rows.append([
        {
            "text": "🔙 Назад",
            "callback_data": "topup"
        },
        {
            "text": "❌ Артка",
            "callback_data": "menu"
        }
    ])

    edit(
        chat,
        message_id,
        "Введите ID аккаунта или "
        "выберите один из доступных.",
        kb(rows)
    )


def ask_amount(chat):
    USERS[chat]["state"] = (
        "topup_amount"
    )

    send(
        chat,
        "Толуктоо суммасын көрсөтүңүз!\n\n"
        "Минималдуу: 500 KGS\n"
        "Максимально: 500 000 KGS",
        back_kb()
    )


def create_topup(chat, amount):
    global NEXT_TOPUP_ID

    user = USERS[chat]

    item = {
        "request_id":
            NEXT_TOPUP_ID,
        "chat_id":
            chat,
        "account_id":
            user.get("account_id"),
        "amount":
            amount,
        "status":
            "awaiting_receipt",
        "receipt_message_id":
            None
    }

    TOPUPS[
        NEXT_TOPUP_ID
    ] = item

    NEXT_TOPUP_ID += 1

    return item


def show_payment(chat, item):
    amount = f'{item["amount"]:,}'.replace(
        ",",
        " "
    )

    caption = (
        f'🆔 ID: {item["account_id"]}\n'
        f'💰 Төлөм суммасы: {amount} KGS\n'
        "🎁 Бонус: 0 KGS\n\n"
        "КӨРСӨТУЛГӨН СУММАНЫ эсепке "
        "жөнөтүңүз жана ЧЕКТИ ЖӨНӨТҮҢҮЗ"
    )

    result = send_photo(
        chat,
        get_qr_file(),
        caption,
        bank_keyboard(
            item["amount"]
        )
    )

    if not result or not result.get("ok"):
        print(
            "sendPhoto result:",
            result
        )

        send(
            chat,
            "⚠️ QR-кодду жөнөтүүдө ката кетти."
        )


# ============================================================
# RECEIPT
# ============================================================
def latest_topup(chat):
    items = [
        x for x in TOPUPS.values()
        if x["chat_id"] == chat
        and x["status"] ==
            "awaiting_receipt"
    ]

    if not items:
        return None

    return max(
        items,
        key=lambda x:
            x["request_id"]
    )


def handle_receipt(message):
    chat = message["chat"]["id"]

    item = latest_topup(chat)

    if not item:
        delete(
            chat,
            message["message_id"]
        )

        send(
            chat,
            "Сначала создайте заявку "
            "на пополнение.",
            menu_kb()
        )
        return

    item["status"] = (
        "receipt_received"
    )

    item["receipt_message_id"] = (
        message["message_id"]
    )

    amount = f'{item["amount"]:,}'.replace(
        ",",
        " "
    )

    send(
        ADMIN_ID,
        "📥 НОВАЯ ЗАЯВКА "
        "НА ПОПОЛНЕНИЕ\n\n"
        f'🆔 ID аккаунта: '
        f'{item["account_id"]}\n'
        f'💰 Сумма: {amount} KGS\n'
        "🎁 Бонус: 0 KGS\n"
        "💰 Комиссия: 0%\n\n"
        f"👤 Telegram ID: {chat}",
        kb([
            [
                {
                    "text": "✅ Подтвердить",
                    "callback_data":
                        "approve_"
                        + str(
                            item["request_id"]
                        )
                },
                {
                    "text": "❌ Отклонить",
                    "callback_data":
                        "reject_"
                        + str(
                            item["request_id"]
                        )
                }
            ]
        ])
    )

    copy_message(
        ADMIN_ID,
        chat,
        message["message_id"]
    )

    delete(
        chat,
        message["message_id"]
    )

    send(
        chat,
        "✅Ваша заявка принята "
        "на проверку!\n\n"
        f'🆔 ID: {item["account_id"]}\n'
        f'💵 Сумма: {amount} KGS\n'
        "🎁 Бонус: 0 KGS\n"
        "💰 Комиссия: 0%\n\n"
        "⚠️ Пополнение занимает "
        "от 1 секунды до 10 минут.\n"
        "Пожалуйста подождите!\n\n"
        "⚠️При сложностях до 3 Часов!\n\n"
        "✅Вы получите уведомление "
        "о зачислении средств!\n\n"
        "Если возникли проблемы 👇\n"
        "👨‍💻Оператор: "
        "@xkassasupport_bot @xkassa"
    )


# ============================================================
# WITHDRAW
# ============================================================
def withdraw_menu(chat, message_id):
    USERS[chat]["state"] = (
        "withdraw_method"
    )

    edit(
        chat,
        message_id,
        "Выберите метод вывода",
        kb([
            [
                {
                    "text": "О!Деньги",
                    "callback_data":
                        "wd_odengi"
                }
            ],
            [
                {
                    "text": "Компаньон",
                    "callback_data":
                        "wd_kompanion"
                }
            ],
            [
                {
                    "text": "Оптима",
                    "callback_data":
                        "wd_optima"
                }
            ],
            [
                {
                    "text": "(QR) Любой Банк",
                    "callback_data":
                        "wd_qr"
                }
            ],
            [
                {
                    "text": "MBank",
                    "callback_data":
                        "wd_mbank"
                }
            ],
            [
                {
                    "text": "❌ Артка",
                    "callback_data":
                        "menu"
                }
            ]
        ])
    )


def ask_wallet(chat, message_id, method):
    USERS[chat]["state"] = (
        "withdraw_wallet"
    )

    USERS[chat]["withdraw_method"] = (
        method
    )

    edit(
        chat,
        message_id,
        "Введите номер кошелька "
        "или отправьте QR-код.",
        back_kb()
    )


def ask_withdraw_id(chat):
    user = USERS[chat]

    user["state"] = (
        "withdraw_id"
    )
    if user.get("account_id"):
        send(
            chat,
            "Введите ID аккаунта "
            "или выберите один из доступных.",
            kb([
                [
                    {
                        "text":
                            str(
                                user["account_id"]
                            ),
                        "callback_data":
                            "saved_withdraw_id"
                    }
                ],
                [
                    {
                        "text": "🔙 Назад",
                        "callback_data":
                            "withdraw"
                    },
                    {
                        "text": "❌ Артка",
                        "callback_data":
                            "menu"
                    }
                ]
            ])
        )
    else:
        send(
            chat,
            "🛑 Вывод доступен только "
            "тем пользователям, которые "
            "осуществляли пополнение "
            "через нашего бота.",
            back_kb()
        )


# ============================================================
# TICKETS
# ============================================================
def tickets(chat, message_id):
    USERS[chat]["state"] = "menu"

    edit(
        chat,
        message_id,
        "🎟️ Билеттериңиз:\n\n"
        "💎 Platinum: 0\n"
        "🏆 Gold: 0\n"
        "🪩 Silver: 0\n\n"
        "🏆 Ар бир ишемби күнү "
        "саат 20:00дө БИЛЕТ алган "
        "катышуучулар арасында "
        "байгелерди ойнотобуз!",
        kb([
            [
                {
                    "text": "🟰 Меню",
                    "callback_data": "menu"
                }
            ]
        ])
    )


# ============================================================
# ADMIN
# ============================================================
def admin_kb():
    return kb([
        [
            {
                "text": "📥 Пополнения",
                "callback_data":
                    "admin_topups"
            },
            {
                "text": "📤 Выводы",
                "callback_data":
                    "admin_withdraws"
            }
        ],
        [
            {
                "text": "👥 Пользователи",
                "callback_data":
                    "admin_users"
            },
            {
                "text": "🔄 Обновить",
                "callback_data":
                    "admin"
            }
        ]
    ])


def admin_panel(chat, message_id=None):
    if chat != ADMIN_ID:
        return

    topups = sum(
        x["status"] ==
        "receipt_received"
        for x in TOPUPS.values()
    )

    withdraws = sum(
        x["status"] == "pending"
        for x in WITHDRAWS.values()
    )

    text = (
        "👨‍💻 Панель управления\n\n"
        f"📥 Новые пополнения: "
        f"{topups}\n"
        f"📤 Новые выводы: "
        f"{withdraws}\n"
        f"👥 Пользователей: "
        f"{len(USERS)}"
    )

    if message_id:
        edit(
            chat,
            message_id,
            text,
            admin_kb()
        )
    else:
        send(
            chat,
            text,
            admin_kb()
        )


# ============================================================
# CALLBACKS
# ============================================================
def return_menu(query):
    chat = query["message"]["chat"]["id"]
    message_id = (
        query["message"]["message_id"]
    )

    USERS.setdefault(
        chat,
        {"state": "menu"}
    )["state"] = "menu"

    # QR is a photo, so do not call editMessageText on it.
    if query["message"].get("photo"):
        delete(
            chat,
            message_id
        )

        send(
            chat,
            main_text(USERS[chat]),
            menu_kb()
        )

    else:
        edit(
            chat,
            message_id,
            main_text(USERS[chat]),
            menu_kb()
        )


def handle_callback(query):
    data = query.get(
        "data",
        ""
    )

    chat = query["message"]["chat"]["id"]
    message_id = (
        query["message"]["message_id"]
    )

    if data == "menu":
        return_menu(query)

    elif data == "topup":
        show_topup(
            chat,
            message_id
        )

    elif data == "topup_qr":
        ask_topup_id(
            chat,
            message_id
        )

    elif data == "saved_topup_id":
        ask_amount(chat)

    elif data == "withdraw":
        withdraw_menu(
            chat,
            message_id
        )

    elif data.startswith("wd_"):
        ask_wallet(
            chat,
            message_id,
            data[3:]
        )

    elif data == "saved_withdraw_id":
        USERS[chat]["state"] = (
            "withdraw_amount"
        )

        send(
            chat,
            "Введите сумму вывода.",
            back_kb()
        )

    elif data == "tickets":
        tickets(
            chat,
            message_id
        )

    elif data == "instructions":
        edit(
            chat,
            message_id,
            "📚 Инструкция\n\n"
            "1️⃣ Нажмите «➕ Толтуруу».\n"
            "2️⃣ Выберите способ пополнения.\n"
            "3️⃣ Введите ID аккаунта.\n"
            "4️⃣ Укажите сумму пополнения.\n"
            "5️⃣ Выберите свой банк и выполните перевод.\n"
            "6️⃣ После оплаты отправьте чек боту.\n\n"
            "Если возникли проблемы, обратитесь в поддержку.",
            back_kb()
        )

    elif data == "admin":
        if chat == ADMIN_ID:
            admin_panel(
                chat,
                message_id
            )
        else:
            answer(
                query["id"],
                "Нет доступа."
            )
            return

    elif data == "admin_topups":
        if chat != ADMIN_ID:
            answer(
                query["id"],
                "Нет доступа."
            )
            return

        items = [
            x for x in TOPUPS.values()
            if x["status"] ==
                "receipt_received"
        ]

        if not items:
            text = (
                "📥 Новых пополнений нет."
            )
        else:
            lines = [
                "📥 Новые пополнения:",
                ""
            ]

            for item in items:
                lines.append(
                    f'#{item["request_id"]} | '
                    f'ID {item["account_id"]} | '
                    f'{item["amount"]} KGS'
                )

            text = "\n".join(lines)

        edit(
            chat,
            message_id,
            text,
            admin_kb()
        )

    elif data == "admin_withdraws":
        if chat != ADMIN_ID:
            answer(
                query["id"],
                "Нет доступа."
            )
            return

        items = [
            x for x in WITHDRAWS.values()
            if x["status"] ==
                "pending"
        ]

        if not items:
            text = (
                "📤 Новых выводов нет."
            )
        else:
            lines = [
                "📤 Новые выводы:",
                ""
            ]

            for item in items:
                lines.append(
                    f'#{item["request_id"]} | '
                    f'ID {item["account_id"]} | '
                    f'{item["amount"]} KGS'
                )

            text = "\n".join(lines)

        edit(
            chat,
            message_id,
            text,
            admin_kb()
        )

    elif data == "admin_users":
        if chat != ADMIN_ID:
            answer(
                query["id"],
                "Нет доступа."
            )
            return

        lines = [
            f"👥 Пользователей: "
            f"{len(USERS)}",
            ""
        ]

        for uid, user in list(
            USERS.items()
        )[:30]:
            lines.append(
                f'{uid} | баланс: '
                f'{user.get("balance", 0)} KGS'
            )

        edit(
            chat,
            message_id,
            "\n".join(lines),
            admin_kb()
        )

    elif data.startswith("approve_"):
        if chat != ADMIN_ID:
            answer(
                query["id"],
                "Нет доступа."
            )
            return

        rid = int(
            data.split("_", 1)[1]
        )

        item = TOPUPS.get(rid)

        if item and item["status"] == (
            "receipt_received"
        ):
            item["status"] = "approved"

            user = USERS[
                item["chat_id"]
            ]

            user["balance"] = (
                user.get("balance", 0)
                + item["amount"]
            )

            send(
                item["chat_id"],
                "✅ Пополнение подтверждено!\n\n"
                f'🆔 ID: '
                f'{item["account_id"]}\n'
                f'💰 Сумма: '
                f'{item["amount"]} KGS\n'
                "🎁 Бонус: 0 KGS"
            )

            edit(
                chat,
                message_id,
                f"✅ Заявка #{rid} "
                "подтверждена.",
                admin_kb()
            )

    elif data.startswith("reject_"):
        if chat != ADMIN_ID:
            answer(
                query["id"],
                "Нет доступа."
            )
            return

        rid = int(
            data.split("_", 1)[1]
        )

        item = TOPUPS.get(rid)

        if item and item["status"] == (
            "receipt_received"
        ):
            item["status"] = "rejected"

            send(
                item["chat_id"],
                "Ваш перевод не поступил!\n"
                "Свяжитесь с Оператором!\n\n"
                "@xkassasupport_bot @xkassa"
            )

            send(
                item["chat_id"],
                main_text(
                    USERS[item["chat_id"]]
                ),
                menu_kb()
            )

            edit(
                chat,
                message_id,
                f"❌ Заявка #{rid} "
                "отклонена.",
                admin_kb()
            )

    answer(query["id"])


# ============================================================
# USER TEXT
# ============================================================
def handle_text(message):
    user = ensure_user(message)
    chat = message["chat"]["id"]

    text = message.get(
        "text",
        ""
    ).strip()

    state = user.get(
        "state",
        "menu"
    )

    if state == "topup_id":
        delete(
            chat,
            message["message_id"]
        )

        if not text.isdigit():
            send(
                chat,
                "❌ ID должен содержать "
                "только цифры."
            )
            return

        user["account_id"] = text

        ask_amount(chat)
        return

    if state == "topup_amount":
        delete(
            chat,
            message["message_id"]
        )

        clean = (
            text
            .replace(" ", "")
            .replace(",", "")
        )

        if not clean.isdigit():
            send(
                chat,
                "❌ Введите сумму "
                "только цифрами."
            )
            return

        amount = int(clean)

        if amount < MIN_AMOUNT:
            send(
                chat,
                "❌ Минимальная сумма: "
                "500 KGS"
            )
            return

        if amount > MAX_AMOUNT:
            send(
                chat,
                "❌ Максимальная сумма: "
                "500 000 KGS"
            )
            return

        item = create_topup(
            chat,
            amount
        )

        user["state"] = (
            "awaiting_receipt"
        )

        # IMPORTANT:
        # This call is intentionally simple and is the first
        # thing that happens after a valid amount.
        show_payment(
            chat,
            item
        )

        return

    if state == "withdraw_wallet":
        user["wallet"] = text

        delete(
            chat,
            message["message_id"]
        )

        user["state"] = (
            "withdraw_id"
        )

        ask_withdraw_id(chat)
        return

    if state == "withdraw_id":
        delete(
            chat,
            message["message_id"]
        )

        if not user.get("account_id"):
            send(
                chat,
                "🛑 Сначала пополните "
                "баланс через бота."
            )
            return

        if text != str(
            user["account_id"]
        ):
            send(
                chat,
                "🛑 ID не совпадает "
                "с аккаунтом пополнения."
            )
            return

        user["state"] = (
            "withdraw_amount"
        )

        send(
            chat,
            "Введите сумму вывода.",
            back_kb()
        )
        return

    if state == "withdraw_amount":
        delete(
            chat,
            message["message_id"]
        )

        clean = (
            text
            .replace(" ", "")
            .replace(",", "")
        )

        if not clean.isdigit():
            send(
                chat,
                "❌ Введите сумму "
                "только цифрами."
            )
            return

        amount = int(clean)

        if amount <= 0:
            send(
                chat,
                "❌ Сумма должна быть "
                "больше 0."
            )
            return

        if amount > user.get(
            "balance",
            0
        ):
            send(
                chat,
                "❌ Недостаточно средств."
            )
            return

        global NEXT_WITHDRAW_ID

        item = {
            "request_id":
                NEXT_WITHDRAW_ID,
            "chat_id":
                chat,
            "account_id":
                user["account_id"],
            "wallet":
                user.get("wallet"),
            "method":
                user.get(
                    "withdraw_method"
                ),
            "amount":
                amount,
            "status":
                "pending"
        }

        WITHDRAWS[
            NEXT_WITHDRAW_ID
        ] = item

        NEXT_WITHDRAW_ID += 1

        send(
            ADMIN_ID,
            "📤 НОВАЯ ЗАЯВКА "
            "НА ВЫВОД\n\n"
            f'🆔 ID: '
            f'{item["account_id"]}\n'
            f'💰 Сумма: '
            f'{amount} KGS\n'
            f'💳 Кошелёк: '
            f'{item["wallet"]}\n'
            f'🏦 Метод: '
            f'{item["method"]}'
        )

        user["state"] = "menu"

        send(
            chat,
            "✅ Заявка на вывод "
            "принята на проверку."
        )

        return

    # Any other user text disappears.
    delete(
        chat,
        message["message_id"]
    )

    send(
        chat,
        "Используйте кнопки меню.",
        menu_kb()
    )


# ============================================================
# UPDATE PROCESSING
# ============================================================
def process_update(update):
    if "callback_query" in update:
        try:
            handle_callback(
                update["callback_query"]
            )
        except Exception as e:
            print(
                "CALLBACK ERROR:",
                repr(e)
            )
        return

    message = update.get(
        "message"
    )

    if not message:
        return

    chat = message["chat"]["id"]

    text = message.get(
        "text",
        ""
    ).strip()

    if text.startswith("/start"):
        start(message)
        return

    if text == "/admin":
        if chat == ADMIN_ID:
            admin_panel(
                ADMIN_ID
            )
        else:
            send(
                chat,
                "⛔ Доступ запрещён."
            )
        return

    user = ensure_user(message)

    # Receipt photo/document.
    if user.get("state") == (
        "awaiting_receipt"
    ):
        if (
            "photo" in message
            or "document" in message
        ):
            handle_receipt(message)
            return

    if "text" in message:
        try:
            handle_text(message)
        except Exception as e:
            print(
                "TEXT ERROR:",
                repr(e)
            )
            send(
                chat,
                "⚠️ Произошла ошибка. "
                "Попробуйте ещё раз."
            )
        return

    delete(
        chat,
        message.get("message_id")
    )


# ============================================================
# RUN
# ============================================================
def run():
    if not TOKEN:
        print("CONFIG ERROR: set BOT_TOKEN in Railway Variables.")
        return

    load_state()

    api(
        "deleteWebhook",
        {
            "drop_pending_updates":
                False
        }
    )

    # Configure Telegram's native description card.
    set_bot_description()

    print("BOT STARTED")
    print("ADMIN ID:", ADMIN_ID)

    offset = None

    while True:
        try:
            params = {
                "timeout": 50,
                "allowed_updates":
                    json.dumps([
                        "message",
                        "callback_query"
                    ])
            }

            if offset is not None:
                params["offset"] = offset

            result = api(
                "getUpdates",
                params,
                timeout=65
            )

            if not result or not result.get(
                "ok"
            ):
                time.sleep(3)
                continue

            for update in result.get(
                "result",
                []
            ):
                offset = (
                    update["update_id"]
                    + 1
                )

                try:
                    process_update(update)
                finally:
                    save_state()

        except KeyboardInterrupt:
            print("BOT STOPPED")
            break

        except Exception as e:
            print(
                "LOOP ERROR:",
                repr(e)
            )
            time.sleep(5)


if __name__ == "__main__":
    run()