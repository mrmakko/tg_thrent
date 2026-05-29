from __future__ import annotations

import html
import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from db import add_application, connect, init_db, load_session, save_session


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
DATE_FORMAT = "%d.%m.%y"
PERIOD_HINT = "DD.MM.YY - DD.MM.YY"
OPTIONAL_FIELDS = {"housing_special_requirements", "transport_model", "transport_special_requirements"}
CONTACT_METHODS = [
    ("telegram", "Telegram"),
    ("phone", "Phone"),
    ("whatsapp", "WhatsApp"),
]
DELIVERY_SLOTS = [
    ("09:00-11:00", "09:00-11:00"),
    ("11:00-13:00", "11:00-13:00"),
    ("13:00-15:00", "13:00-15:00"),
    ("15:00-17:00", "15:00-17:00"),
    ("17:00-19:00", "17:00-19:00"),
    ("19:00-21:00", "19:00-21:00"),
]


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        raise SystemExit(f"Missing config: {CONFIG_PATH}. Copy config.example.json to config.json and fill it in.")
    with CONFIG_PATH.open("r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    if not cfg.get("bot_token"):
        raise SystemExit("config.json must contain bot_token")
    cfg.setdefault("database_path", str(ROOT / "rentbot.sqlite3"))
    cfg.setdefault("poll_timeout_seconds", 25)
    cfg.setdefault("request_timeout_seconds", 65)
    return cfg


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def clean_text(value: str) -> str:
    return " ".join(value.strip().split())


def split_multi(value: str) -> list[str]:
    items: list[str] = []
    for part in value.replace(";", ",").replace("\n", ",").split(","):
        item = clean_text(part)
        if item and item not in items:
            items.append(item)
    return items


def parse_rental_period(value: str) -> str:
    parts = [part.strip() for part in value.split(" - ", 1)]
    if len(parts) != 2:
        raise ValueError(f"Use format: {PERIOD_HINT}")
    try:
        start = datetime.strptime(parts[0], DATE_FORMAT)
        end = datetime.strptime(parts[1], DATE_FORMAT)
    except ValueError as exc:
        raise ValueError(f"Use format: {PERIOD_HINT}") from exc
    if end <= start:
        raise ValueError("End date must be after start date.")
    return f"{start.strftime(DATE_FORMAT)} - {end.strftime(DATE_FORMAT)}"


def empty_data() -> dict[str, Any]:
    return {
        "category": None,
        "rental_period": None,
        "housing": {
            "island": None,
            "areas": [],
            "type": None,
            "bedrooms": None,
            "budget_range": None,
            "special_requirements": None,
        },
        "transport": {
            "type": None,
            "subtype": None,
            "model": None,
            "special_requirements": None,
            "delivery": None,
            "delivery_slot": None,
            "delivery_place": None,
            "delivery_location": None,
        },
        "contact": {
            "method": None,
            "value": None,
            "username": None,
        },
    }


def normalize_data(data: dict[str, Any] | None) -> dict[str, Any]:
    normalized = empty_data()
    if not isinstance(data, dict):
        return normalized
    normalized["category"] = data.get("category")
    normalized["rental_period"] = data.get("rental_period")

    housing = data.get("housing")
    if isinstance(housing, dict):
        normalized["housing"].update(housing)
    transport = data.get("transport")
    if isinstance(transport, dict):
        normalized["transport"].update(transport)
    contact = data.get("contact")
    if isinstance(contact, dict):
        normalized["contact"].update(contact)

    if not isinstance(normalized["housing"].get("areas"), list):
        normalized["housing"]["areas"] = []
    return normalized


def pretty_choice(field: str, value: str | None) -> str:
    if not value:
        return "-"
    mapping = {
        "category": {"housing": "Housing", "transport": "Transport", "both": "Both"},
        "housing_island": {"koh_samui": "Koh Samui", "koh_phangan": "Koh Phangan"},
        "housing_type": {"house": "House", "condo": "Condo"},
        "transport_type": {"motorbike": "Motorbike", "car": "Car"},
        "transport_subtype": {
            "small": "Small",
            "mid_size": "Mid size",
            "sport": "Sport",
            "suv": "SUV",
            "premium": "Premium",
            "7_seater": "7-seater",
            "pickup": "Pickup",
        },
        "transport_delivery": {"yes": "Delivery", "no": "Self pickup"},
        "delivery_place": {
            "airport": "Airport",
            "raja_ferry": "Raja Ferry",
            "seatran_ferry": "Seatran Ferry",
            "google_maps": "Google Maps location",
        },
        "contact_method": {"telegram": "Telegram", "phone": "Phone", "whatsapp": "WhatsApp"},
    }
    return mapping.get(field, {}).get(value, value)


def get_field(data: dict[str, Any], field: str) -> Any:
    if field == "category":
        return data.get("category")
    if field == "rental_period":
        return data.get("rental_period")
    if field == "housing_island":
        return data["housing"]["island"]
    if field == "housing_areas":
        return data["housing"]["areas"]
    if field == "housing_type":
        return data["housing"]["type"]
    if field == "housing_bedrooms":
        return data["housing"]["bedrooms"]
    if field == "housing_budget_range":
        return data["housing"]["budget_range"]
    if field == "housing_special_requirements":
        return data["housing"]["special_requirements"]
    if field == "transport_type":
        return data["transport"]["type"]
    if field == "transport_subtype":
        return data["transport"]["subtype"]
    if field == "transport_model":
        return data["transport"]["model"]
    if field == "transport_special_requirements":
        return data["transport"]["special_requirements"]
    if field == "transport_delivery":
        return data["transport"]["delivery"]
    if field == "transport_delivery_slot":
        return data["transport"]["delivery_slot"]
    if field == "transport_delivery_place":
        return data["transport"]["delivery_place"]
    if field == "transport_delivery_location":
        return data["transport"]["delivery_location"]
    if field == "contact_method":
        return data["contact"]["method"]
    if field == "contact_value":
        return data["contact"]["value"]
    if field == "contact_username":
        return data["contact"].get("username")
    raise KeyError(field)


def section_title(category: str | None) -> str:
    return {"housing": "Housing", "transport": "Transport", "both": "Housing + transport"}.get(category or "", "Request")


INPUT_SPECS = {
    "rental_period": {"kind": "text", "prompt": f"Send rental period in this format: {PERIOD_HINT}"},
    "housing_island": {
        "kind": "choice",
        "prompt": "Choose the island.",
        "options": [("koh_samui", "Koh Samui"), ("koh_phangan", "Koh Phangan")],
    },
    "housing_areas": {"kind": "text", "prompt": "Send one or more areas, separated by commas."},
    "housing_type": {
        "kind": "choice",
        "prompt": "Choose the property type.",
        "options": [("house", "House"), ("condo", "Condo")],
    },
    "housing_bedrooms": {"kind": "text", "prompt": "Send the bedroom count or range."},
    "housing_budget_range": {"kind": "text", "prompt": "Send the budget range."},
    "housing_special_requirements": {"kind": "text", "prompt": "Send housing special requirements or '-' for none."},
    "transport_type": {
        "kind": "choice",
        "prompt": "Choose the transport type.",
        "options": [("motorbike", "Motorbike"), ("car", "Car")],
    },
    "transport_subtype": {"kind": "choice", "prompt": "Choose the transport class."},
    "transport_model": {"kind": "text", "prompt": "Send an optional transport model or '-' for none."},
    "transport_special_requirements": {"kind": "text", "prompt": "Send transport special requirements or '-' for none."},
    "transport_delivery": {
        "kind": "choice",
        "prompt": "Choose how you want to receive the vehicle.",
        "options": [("no", "Self pickup"), ("yes", "Delivery")],
    },
    "transport_delivery_slot": {
        "kind": "choice",
        "prompt": "Choose a delivery time slot.",
        "options": DELIVERY_SLOTS,
    },
    "transport_delivery_place": {
        "kind": "choice",
        "prompt": "Choose delivery place.",
        "options": [
            ("airport", "Airport"),
            ("raja_ferry", "Raja Ferry"),
            ("seatran_ferry", "Seatran Ferry"),
            ("google_maps", "Google Maps location"),
        ],
    },
    "transport_delivery_location": {"kind": "text", "prompt": "Send Google Maps link, place text, or Telegram location."},
    "contact_method": {
        "kind": "choice",
        "prompt": "Choose how we should contact you.",
        "options": CONTACT_METHODS,
    },
    "contact_value": {"kind": "text", "prompt": "Send your phone number as text."},
}


def category_steps(category: str) -> list[str]:
    steps = ["rental_period"]
    if category in {"housing", "both"}:
        steps.extend(
            [
                "housing_island",
                "housing_areas",
                "housing_type",
                "housing_bedrooms",
                "housing_budget_range",
                "housing_special_requirements",
            ]
        )
    if category in {"transport", "both"}:
        steps.extend(
            [
                "transport_type",
                "transport_subtype",
                "transport_model",
                "transport_special_requirements",
                "transport_delivery",
                "transport_delivery_slot",
                "transport_delivery_place",
                "transport_delivery_location",
            ]
        )
    return steps


def active_steps(data: dict[str, Any]) -> list[str]:
    steps = category_steps(data["category"])
    t = data["transport"]
    if data["category"] not in {"transport", "both"} or t.get("delivery") != "yes":
        steps = [step for step in steps if not step.startswith("transport_delivery_")]
    elif t.get("delivery_place") != "google_maps":
        steps = [step for step in steps if step != "transport_delivery_location"]
    steps.append("contact_method")
    if data["contact"].get("method") in {"phone", "whatsapp"}:
        steps.append("contact_value")
    return steps


def first_missing_step(data: dict[str, Any]) -> str | None:
    if not data.get("category"):
        return "category"
    for field in active_steps(data):
        if field in OPTIONAL_FIELDS:
            continue
        if not get_field(data, field):
            return field
    return None


def next_sequence_field(data: dict[str, Any], field: str) -> str | None:
    steps = active_steps(data)
    idx = steps.index(field)
    return steps[idx + 1] if idx + 1 < len(steps) else None


def required_submission_ready(data: dict[str, Any]) -> bool:
    if not data.get("category") or not data.get("rental_period"):
        return False
    if data["category"] in {"housing", "both"}:
        h = data["housing"]
        if not h["island"] or not h["areas"] or not h["type"] or not h["bedrooms"] or not h["budget_range"]:
            return False
    if data["category"] in {"transport", "both"}:
        t = data["transport"]
        if not t["type"] or not t["subtype"] or not t["delivery"]:
            return False
        if t["delivery"] == "yes" and (not t["delivery_slot"] or not t["delivery_place"]):
            return False
        if t["delivery_place"] == "google_maps" and not t["delivery_location"]:
            return False
    c = data["contact"]
    if not c["method"] or not c["value"]:
        return False
    return True


def missing_required_fields(data: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    if not data.get("category"):
        missing.append("category")
    if not data.get("rental_period"):
        missing.append("rental_period")
    if data.get("category") in {"housing", "both"}:
        h = data["housing"]
        if not h["island"]:
            missing.append("housing_island")
        if not h["areas"]:
            missing.append("housing_areas")
        if not h["type"]:
            missing.append("housing_type")
        if not h["bedrooms"]:
            missing.append("housing_bedrooms")
        if not h["budget_range"]:
            missing.append("housing_budget_range")
    if data.get("category") in {"transport", "both"}:
        t = data["transport"]
        if not t["type"]:
            missing.append("transport_type")
        if not t["subtype"]:
            missing.append("transport_subtype")
        if not t["delivery"]:
            missing.append("transport_delivery")
        if t["delivery"] == "yes":
            if not t["delivery_slot"]:
                missing.append("transport_delivery_slot")
            if not t["delivery_place"]:
                missing.append("transport_delivery_place")
            if t["delivery_place"] == "google_maps" and not t["delivery_location"]:
                missing.append("transport_delivery_location")
    c = data["contact"]
    if not c["method"]:
        missing.append("contact_method")
    elif not c["value"]:
        missing.append("contact_value")
    return missing


def field_label(field: str) -> str:
    labels = {
        "category": "Category",
        "rental_period": "Rental period",
        "housing_island": "Island",
        "housing_areas": "Areas",
        "housing_type": "Property type",
        "housing_bedrooms": "Bedrooms",
        "housing_budget_range": "Budget range",
        "housing_special_requirements": "Housing requirements",
        "transport_type": "Transport type",
        "transport_subtype": "Transport class",
        "transport_model": "Model",
        "transport_special_requirements": "Transport requirements",
        "transport_delivery": "Delivery",
        "transport_delivery_slot": "Delivery slot",
        "transport_delivery_place": "Delivery place",
        "transport_delivery_location": "Delivery location",
        "contact_method": "Contact method",
        "contact_value": "Contact value",
    }
    return labels[field]


def render_request(data: dict[str, Any]) -> str:
    lines = ["<b>Rental request</b>", f"<b>Type:</b> {esc(section_title(data.get('category')))}"]
    lines.append(f"<b>Rental period:</b> {esc(data['rental_period'] or '-')}")

    if data.get("category") in {"housing", "both"}:
        h = data["housing"]
        lines.append("<b>Housing</b>")
        lines.append(f"Island: {esc(pretty_choice('housing_island', h['island']))}")
        lines.append(f"Areas: {esc(', '.join(h['areas']) if h['areas'] else '-')}")
        lines.append(f"Type: {esc(pretty_choice('housing_type', h['type']))}")
        lines.append(f"Bedrooms: {esc(h['bedrooms'] or '-')}")
        lines.append(f"Budget range: {esc(h['budget_range'] or '-')}")
        lines.append(f"Special requirements: {esc(h['special_requirements'] or '-')}")

    if data.get("category") in {"transport", "both"}:
        t = data["transport"]
        lines.append("<b>Transport</b>")
        lines.append(f"Type: {esc(pretty_choice('transport_type', t['type']))}")
        lines.append(f"Class: {esc(pretty_choice('transport_subtype', t['subtype']))}")
        lines.append(f"Model: {esc(t['model'] or '-')}")
        lines.append(f"Special requirements: {esc(t['special_requirements'] or '-')}")
        lines.append(f"Delivery: {esc(pretty_choice('transport_delivery', t['delivery']))}")
        if t["delivery"] == "yes":
            lines.append(f"Delivery slot: {esc(t['delivery_slot'] or '-')}")
            lines.append(f"Delivery place: {esc(pretty_choice('delivery_place', t['delivery_place']))}")
            if t["delivery_place"] == "google_maps":
                lines.append(f"Delivery location: {esc(t['delivery_location'] or '-')}")

    c = data["contact"]
    lines.append("<b>Contact</b>")
    lines.append(f"Method: {esc(pretty_choice('contact_method', c['method']))}")
    lines.append(f"Value: {esc(c['value'] or '-')}")

    return "\n".join(lines)


def prompt_text(state: str, data: dict[str, Any]) -> str:
    if state == "category":
        return "Choose the request category."
    if state in {"edit"}:
        return "Pick a field to edit."
    if state == "done":
        return "Stored and ready for a new request."
    if state.startswith("input:") or state.startswith("edit_input:"):
        field = state.split(":", 1)[1]
        if field == "category":
            return "Choose the request category."
        if field == "contact_value":
            method = data["contact"].get("method")
            if method == "whatsapp":
                return "Send your WhatsApp phone number as text."
            return "Send your phone number as text."
        return INPUT_SPECS[field]["prompt"]
    return "Review the request and send it."


def render_message(state: str, data: dict[str, Any], note: str | None = None) -> tuple[str, list[list[dict[str, str]]]]:
    lines = [render_request(data)]
    if note:
        lines.append(f"\n{esc(note)}")
    lines.append(f"\n<b>Current:</b> {esc(prompt_text(state, data))}")
    if state == "edit":
        lines.append("\nUse Edit to jump to any previous field.")
    text = "\n".join(lines)
    if len(text) > 3800:
        text = text[:3800] + "\n\n..."
    return text, keyboard_for_state(state, data)


def option_rows(field: str, options: list[tuple[str, str]], size: int = 2) -> list[list[dict[str, str]]]:
    buttons = [{"text": label, "callback_data": f"f|{field}|{value}"} for value, label in options]
    return [buttons[idx : idx + size] for idx in range(0, len(buttons), size)]


def keyboard_for_state(state: str, data: dict[str, Any]) -> list[list[dict[str, str]]]:
    if state == "category":
        return [
            [{"text": "Housing", "callback_data": "f|category|housing"}],
            [{"text": "Transport", "callback_data": "f|category|transport"}],
            [{"text": "Both", "callback_data": "f|category|both"}],
        ]

    if state == "edit":
        fields = ["category", "rental_period"]
        if data.get("category") in {"housing", "both"}:
            fields.extend(
                [
                    "housing_island",
                    "housing_areas",
                    "housing_type",
                    "housing_bedrooms",
                    "housing_budget_range",
                    "housing_special_requirements",
                ]
            )
        if data.get("category") in {"transport", "both"}:
            fields.extend(["transport_type", "transport_subtype", "transport_model", "transport_special_requirements", "transport_delivery"])
            if data["transport"].get("delivery") == "yes":
                fields.extend(["transport_delivery_slot", "transport_delivery_place"])
                if data["transport"].get("delivery_place") == "google_maps":
                    fields.append("transport_delivery_location")
        fields.extend(["contact_method", "contact_value"])
        rows = [[{"text": field_label(field), "callback_data": f"e|{field}"}] for field in fields]
        rows.append([{"text": "Back to review", "callback_data": "a|review"}])
        return rows

    if state == "review":
        return [[{"text": "Edit", "callback_data": "a|edit"}, {"text": "Send", "callback_data": "a|send"}]]

    if state == "done":
        return [[{"text": "New request", "callback_data": "a|restart"}]]

    if state.startswith("input:") or state.startswith("edit_input:"):
        field = state.split(":", 1)[1]
        if field == "category":
            rows = [
                [{"text": "Housing", "callback_data": "f|category|housing"}],
                [{"text": "Transport", "callback_data": "f|category|transport"}],
                [{"text": "Both", "callback_data": "f|category|both"}],
            ]
            if state.startswith("edit_input:"):
                rows.append([{"text": "Back", "callback_data": "a|edit"}])
            return rows
        spec = INPUT_SPECS[field]
        rows: list[list[dict[str, str]]] = []
        if field == "contact_method":
            rows.extend(option_rows(field, spec["options"], size=1))
        elif field == "transport_subtype":
            if data["transport"].get("type") == "car":
                options = [("small", "Small"), ("suv", "SUV"), ("premium", "Premium"), ("7_seater", "7-seater"), ("pickup", "Pickup")]
            else:
                options = [("small", "Small"), ("mid_size", "Mid size"), ("sport", "Sport")]
            rows.extend(option_rows(field, options))
        elif spec["kind"] == "choice":
            rows.extend(option_rows(field, spec["options"]))
        elif field in OPTIONAL_FIELDS:
            rows.append([{"text": "Skip", "callback_data": f"s|{field}"}])
        if state.startswith("edit_input:"):
            rows.append([{"text": "Back", "callback_data": "a|edit"}])
        rows.append([{"text": "Restart", "callback_data": "a|restart"}])
        return rows

    return [[{"text": "Restart", "callback_data": "a|restart"}]]


class TelegramAPI:
    def __init__(self, token: str, timeout: int) -> None:
        self.base = f"https://api.telegram.org/bot{token}"
        self.timeout = timeout

    def call(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base}/{method}",
            data=json.dumps(payload or {}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if not body.get("ok"):
            raise RuntimeError(body)
        return body["result"]

    def get_updates(self, offset: int | None, timeout: int) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        return self.call("getUpdates", payload)

    def send_message(self, chat_id: int, text: str, keyboard: list[list[dict[str, str]]]) -> dict[str, Any]:
        return self.call(
            "sendMessage",
            {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "reply_markup": {"inline_keyboard": keyboard}},
        )

    def edit_message_text(self, chat_id: int, message_id: int, text: str, keyboard: list[list[dict[str, str]]]) -> dict[str, Any]:
        return self.call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": keyboard},
            },
        )

    def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        self.call("answerCallbackQuery", payload)


def ensure_summary(api: TelegramAPI, conn, session: dict[str, Any], note: str | None = None) -> dict[str, Any]:
    text, keyboard = render_message(session["state"], session["data"], note)
    chat_id = session["chat_id"]
    message_id = session.get("summary_message_id")
    if message_id:
        try:
            api.edit_message_text(chat_id, message_id, text, keyboard)
            return session
        except Exception:
            pass
    msg = api.send_message(chat_id, text, keyboard)
    session["summary_message_id"] = msg["message_id"]
    save_session(conn, session["user_id"], chat_id, session["state"], session["data"], session["summary_message_id"])
    return session


def reset_session(session: dict[str, Any]) -> dict[str, Any]:
    session["state"] = "category"
    session["data"] = empty_data()
    return session


def apply_category(session: dict[str, Any], category: str) -> None:
    session["data"]["category"] = category
    session["data"]["housing"] = empty_data()["housing"]
    session["data"]["transport"] = empty_data()["transport"]


def set_text_value(data: dict[str, Any], field: str, text: str) -> None:
    value = clean_text(text)
    if value.lower() in {"-", "none", "n/a"}:
        value = ""
    if field == "rental_period":
        data["rental_period"] = parse_rental_period(value)
    elif field == "housing_areas":
        data["housing"]["areas"] = split_multi(value)
    elif field == "housing_bedrooms":
        data["housing"]["bedrooms"] = value
    elif field == "housing_budget_range":
        data["housing"]["budget_range"] = value
    elif field == "housing_special_requirements":
        data["housing"]["special_requirements"] = value
    elif field == "transport_model":
        data["transport"]["model"] = value
    elif field == "transport_special_requirements":
        data["transport"]["special_requirements"] = value
    elif field == "transport_delivery_location":
        data["transport"]["delivery_location"] = value
    elif field == "contact_value":
        data["contact"]["value"] = value
        data["contact"]["phone"] = value
    else:
        raise ValueError(field)


def handle_text_input(session: dict[str, Any], field: str, text: str) -> None:
    set_text_value(session["data"], field, text)
    if session["state"].startswith("edit_input:"):
        session["state"] = "review"
        return
    next_field = next_sequence_field(session["data"], field)
    session["state"] = "review" if not next_field else f"input:{next_field}"


def build_submission_text(app_id: int, data: dict[str, Any]) -> str:
    return f"<b>Rental request #{app_id}</b>\n\n{render_request(data)}"


def send_submission(api: TelegramAPI, cfg: dict[str, Any], conn, session: dict[str, Any]) -> str:
    if not required_submission_ready(session["data"]):
        missing = ", ".join(field_label(field) for field in missing_required_fields(session["data"]))
        return f"Missing required fields: {missing}."
    app_id = add_application(
        conn,
        session["user_id"],
        session["chat_id"],
        session.get("username"),
        session["data"],
    )
    target = cfg.get("publication_chat_id")
    if target not in (None, ""):
        try:
            sent = api.call(
                "sendMessage",
                {"chat_id": target, "text": build_submission_text(app_id, session["data"]), "parse_mode": "HTML"},
            )
            conn.execute(
                "UPDATE applications SET status = ?, forwarded_chat_id = ?, forwarded_message_id = ? WHERE id = ?",
                ("submitted", str(target), sent.get("message_id"), app_id),
            )
            conn.commit()
            return f"Stored as #{app_id} and sent to publication chat."
        except Exception as exc:
            return f"Stored as #{app_id}. Forwarding failed: {exc}"
    return f"Stored as #{app_id}."


def handle_callback(api: TelegramAPI, cfg: dict[str, Any], conn, update: dict[str, Any]) -> None:
    cq = update["callback_query"]
    message = cq.get("message") or {}
    from_user = cq["from"]
    user_id = from_user["id"]
    chat_id = message.get("chat", {}).get("id")
    session = load_session(conn, user_id) or {
        "user_id": user_id,
        "chat_id": chat_id,
        "state": "category",
        "data": empty_data(),
        "summary_message_id": message.get("message_id"),
    }
    session["chat_id"] = chat_id or session["chat_id"]
    session.setdefault("username", from_user.get("username") or from_user.get("first_name"))

    note = None
    try:
        data = cq["data"]
        if data == "a|restart":
            reset_session(session)
            session["summary_message_id"] = message.get("message_id") or session.get("summary_message_id")
        elif data == "a|review":
            session["state"] = "review"
        elif data == "a|edit":
            session["state"] = "edit"
        elif data == "a|send":
            note = send_submission(api, cfg, conn, session)
            session["state"] = "done"
        elif data.startswith("f|"):
            _, field, value = data.split("|", 2)
            if field == "category":
                apply_category(session, value)
                session["state"] = "input:" + (first_missing_step(session["data"]) or "rental_period")
            elif INPUT_SPECS[field]["kind"] == "choice":
                if field == "housing_island":
                    session["data"]["housing"]["island"] = value
                elif field == "housing_type":
                    session["data"]["housing"]["type"] = value
                elif field == "transport_type":
                    session["data"]["transport"]["type"] = value
                    session["data"]["transport"]["subtype"] = None
                elif field == "transport_subtype":
                    session["data"]["transport"]["subtype"] = value
                elif field == "transport_delivery":
                    session["data"]["transport"]["delivery"] = value
                    if value == "no":
                        session["data"]["transport"]["delivery_slot"] = None
                        session["data"]["transport"]["delivery_place"] = None
                        session["data"]["transport"]["delivery_location"] = None
                elif field == "transport_delivery_slot":
                    session["data"]["transport"]["delivery_slot"] = value
                elif field == "transport_delivery_place":
                    session["data"]["transport"]["delivery_place"] = value
                    if value != "google_maps":
                        session["data"]["transport"]["delivery_location"] = None
                elif field == "contact_method":
                    session["data"]["contact"]["method"] = value
                    session["data"]["contact"].pop("phone", None)
                    if value == "telegram":
                        username = from_user.get("username")
                        first_name = clean_text(from_user.get("first_name") or "")
                        contact_value = f"@{username}" if username else (first_name or str(user_id))
                        session["data"]["contact"]["value"] = contact_value
                        session["data"]["contact"]["username"] = username
                    else:
                        session["data"]["contact"]["value"] = None
                        session["data"]["contact"]["username"] = from_user.get("username")
                else:
                    raise ValueError(field)
                if field == "contact_method":
                    if value == "telegram":
                        session["state"] = "review" if not session["state"].startswith("edit_input:") else "review"
                    else:
                        session["state"] = "input:contact_value"
                elif session["state"].startswith("edit_input:") and field == "transport_delivery_place" and value == "google_maps":
                    session["state"] = "edit_input:transport_delivery_location"
                elif session["state"].startswith("edit_input:"):
                    session["state"] = "review"
                else:
                    next_field = next_sequence_field(session["data"], field)
                    session["state"] = "review" if not next_field else f"input:{next_field}"
            else:
                raise ValueError(field)
        elif data.startswith("s|"):
            _, field = data.split("|", 1)
            if field not in OPTIONAL_FIELDS:
                raise ValueError(field)
            set_text_value(session["data"], field, "-")
            if session["state"].startswith("edit_input:"):
                session["state"] = "review"
            else:
                next_field = next_sequence_field(session["data"], field)
                session["state"] = "review" if not next_field else f"input:{next_field}"
        elif data.startswith("e|"):
            _, field = data.split("|", 1)
            session["state"] = f"edit_input:{field}"
        else:
            raise ValueError(data)

        save_session(conn, session["user_id"], session["chat_id"], session["state"], session["data"], session["summary_message_id"])
        ensure_summary(api, conn, session, note)
        api.answer_callback_query(cq["id"], "Saved" if data == "a|send" else "Updated")
    except Exception as exc:
        api.answer_callback_query(cq["id"], f"Error: {exc}")


def handle_message(api: TelegramAPI, cfg: dict[str, Any], conn, message: dict[str, Any]) -> None:
    text = message.get("text", "")
    location = message.get("location")
    from_user = message["from"]
    user_id = from_user["id"]
    chat_id = message["chat"]["id"]
    contact = message.get("contact")
    session = load_session(conn, user_id) or {
        "user_id": user_id,
        "chat_id": chat_id,
        "state": "category",
        "data": empty_data(),
        "summary_message_id": None,
    }
    session["chat_id"] = chat_id
    session["username"] = from_user.get("username") or from_user.get("first_name")

    if text.startswith("/start") or text.startswith("/cancel") or text.startswith("/restart"):
        reset_session(session)
        save_session(conn, session["user_id"], session["chat_id"], session["state"], session["data"], session.get("summary_message_id"))
        ensure_summary(api, conn, session)
        return

    if not (session.get("state", "").startswith("input:") or session.get("state", "").startswith("edit_input:")):
        return

    field = session["state"].split(":", 1)[1]
    if not text and location and field == "transport_delivery_location":
        text = f"{location['latitude']},{location['longitude']}"
    if not text and contact and field == "contact_value":
        text = contact.get("phone_number", "")
    if not text:
        return
    if INPUT_SPECS[field]["kind"] == "choice":
        return

    try:
        handle_text_input(session, field, text)
        note = None
    except ValueError as exc:
        note = str(exc)
    save_session(conn, session["user_id"], session["chat_id"], session["state"], session["data"], session.get("summary_message_id"))
    ensure_summary(api, conn, session, note)


def main() -> int:
    cfg = load_config()
    conn = connect(cfg["database_path"])
    init_db(conn)
    api = TelegramAPI(cfg["bot_token"], int(cfg["request_timeout_seconds"]))
    offset = None
    poll_timeout = int(cfg["poll_timeout_seconds"])
    print("bot started", file=sys.stderr)

    while True:
        try:
            updates = api.get_updates(offset, poll_timeout)
            for update in updates:
                offset = update["update_id"] + 1
                if "callback_query" in update:
                    handle_callback(api, cfg, conn, update)
                elif "message" in update:
                    handle_message(api, cfg, conn, update["message"])
        except KeyboardInterrupt:
            return 0
        except Exception as exc:
            print(f"poll error: {exc}", file=sys.stderr)
            time.sleep(2)


if __name__ == "__main__":
    raise SystemExit(main())
