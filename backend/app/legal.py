"""Public privacy policy (/privacy) and terms of use (/terms), readable without an account.

Whoever runs the server is responsible for its users' data, so the pages name them from the
environment: OPENRUN_OPERATOR (name), OPENRUN_CONTACT (email or web address) and OPENRUN_HOSTING
(hosting company and country). What is sent to other services follows the server's configuration.
"""

from __future__ import annotations

import os
from html import escape

from . import i18n
from .i18n import _

UPDATED = "2026-12-25"
GARMIN_PRIVACY = "https://www.garmin.com/privacy/connect"
AI_NAMES = {"anthropic": "Anthropic (Claude)", "nvidia": "NVIDIA", "gemini": "Google (Gemini)", "groq": "Groq",
            "openrouter": "OpenRouter", "openai": "OpenAI"}


def operator() -> str:
    return os.getenv("OPENRUN_OPERATOR") or _("the person who runs this server")


def contact() -> str:
    return os.getenv("OPENRUN_CONTACT") or ""


def ai_name() -> str | None:
    """The outside company that receives data for AI texts; None when there is none (off, or Ollama on this server)."""
    from .ai import coach

    info = coach.provider_info()
    if not info["configured"] or info["provider"] == "ollama":
        return None
    return AI_NAMES.get(info["provider"], info["provider"])


def _contact_line() -> str:
    c = contact()
    return _("Contact: {contact}.", contact=c) if c else _("Contact: the person who invited you.")


def privacy() -> tuple[str, list[tuple[str, list[str]]]]:
    from . import offsite
    from .ai import coach

    ai = ai_name()
    services = [_("Hosting: {name}, where the application and its database run.", name=os.getenv("OPENRUN_HOSTING") or _("the server chosen by the operator"))]
    if ai and coach.chat_enabled():
        services.append(_("AI: {name}. Only if you accept it in the app, it receives your messages to the coach and the training and health data needed to answer, and to write your daily and weekly comments. You can withdraw it in Settings › AI coach.", name=ai))
    elif ai:
        services.append(_("AI: {name}. Only if you accept it in the app, it receives the training and health data needed to write your daily and weekly comments. You can withdraw it in Settings › AI coach.", name=ai))
    else:
        services.append(_("AI: no outside AI company receives data from this server."))
    services += [
        _("Garmin: if you connect your account, OpenRun reads your activities, sleep, heart rate, HRV and similar data, and sends your planned workouts to Garmin Connect. Garmin's own privacy notice applies there: {url}", url=GARMIN_PRIVACY),
        _("intervals.icu: only if you connect it, it receives your planned workouts."),
        _("Open-Meteo: receives the coordinates of your training area for the weather forecast, without your identity."),
        _("OpenStreetMap: your browser downloads the map images of your routes from its servers."),
        _("Your browser's notification service: only if you turn notifications on."),
    ]
    if offsite.enabled():
        services.append(_("Backblaze: stores backup copies, encrypted before they leave the server."))
    return _("Privacy policy"), [
        (_("Who is responsible"), [_("This OpenRun server is run by {name}.", name=operator()), _contact_line()]),
        (_("What is stored"), [
            _("Your account: username, name, a hash of your password (never the password), language and units."),
            _("Your training: plan, activities (with route, pace and heart rate), races, records and settings."),
            _("Health data: sleep, resting heart rate, HRV, and the pain, effort and how-you-feel notes you write."),
            _("Your chat with the AI coach."),
            _("Session tokens of the services you connect. Your Garmin password is never stored."),
            _("Technical log: the address (IP) and page of each request and the sign-ins, only to detect faults and attacks. It is overwritten as it fills up."),
        ]),
        (_("What it is used for"), [
            _("Only to build and adapt your training plan and show you your progress. The legal basis is your consent, which you give when you create the account and when you connect each service, and can withdraw at any time."),
            _("No advertising, no analytics, no sale of data. Your data is not used to train AI models by OpenRun."),
        ]),
        (_("Who receives data"), services),
        (_("How long it is kept"), [
            _("Until you delete it or delete your account. Backup copies disappear within 30 days or so."),
        ]),
        (_("Your rights"), [
            _("In Settings › Account you can download all your data and delete your account with everything in it. In Settings › Data you can disconnect Garmin at any time."),
            _("You can also ask to access, correct, delete, limit or move your data, or object to its use, using the contact above, and complain to your data protection authority."),
        ]),
        (_("Security"), [
            _("Connections are encrypted, each account only sees its own data, and access tokens are only readable by the server. If a breach affected your data, you would be told without undue delay."),
        ]),
        (_("Cookies"), [_("Only one, needed to keep you signed in.")]),
        (_("Age"), [_("OpenRun is for people aged 16 or over.")]),
    ]


def terms() -> tuple[str, list[tuple[str, list[str]]]]:
    return _("Terms of use"), [
        (_("The service"), [
            _("OpenRun is a free, open-source running coach (AGPL-3.0). This server is run by {name}. It is offered as is, without guarantees of availability.", name=operator()),
            _contact_line(),
        ]),
        (_("Not medical advice"), [
            _("Plans, scores and AI answers are general training guidance, not medical advice, and can be wrong. If you have a health condition, pain or doubts, ask a doctor before training, and stop if you feel unwell."),
        ]),
        (_("Your account"), [
            _("Keep your password to yourself and use only accounts and data that are yours. You must be aged 16 or over."),
            _("Do not try to access other people's data, overload the service or use it for anything illegal. Accounts that do can be closed."),
            _("To report abuse or a security problem, use the contact above."),
        ]),
        (_("Garmin and other services"), [
            _("OpenRun is an independent project. It is not made, endorsed or sponsored by Garmin. Garmin and Garmin Connect are trademarks of Garmin Ltd. or its subsidiaries."),
            _("When you connect Garmin you ask OpenRun to read your data from Garmin Connect and to send your planned workouts there. You are responsible for being allowed to upload that content. Each connected service has its own terms."),
            _("Garmin provides its services and data as they are, without guarantees of any kind, and to the extent the law allows neither Garmin nor its licensors are liable to you for the use of OpenRun or of data obtained through Garmin."),
        ]),
        (_("Liability"), [
            _("To the extent the law allows, the operator is not liable for damage arising from the use of this free service. Nothing here limits the rights the law gives you as a consumer."),
        ]),
        (_("Leaving and changes"), [
            _("You can delete your account at any time in Settings › Account. If these terms change in a way that affects you, the app will say so."),
        ]),
    ]


CSS = """:root{color-scheme:light dark}body{font:16px/1.6 system-ui,sans-serif;max-width:44rem;margin:0 auto;padding:24px 16px 64px;
background:#fff;color:#17191c;overflow-wrap:anywhere}h1{font-size:1.7rem;line-height:1.25}h2{font-size:1.1rem;margin:1.8em 0 .4em}ul{padding-left:1.2em;margin:0}
li{margin:.35em 0}a{color:#0b7a6e}nav{display:flex;flex-wrap:wrap;gap:4px 16px}.m{color:#5b6169;font-size:.9rem}
@media(prefers-color-scheme:dark){body{background:#101114;color:#eceef1}a{color:#69d5c4}.m{color:#a0a6ae}}"""


def page(doc: str, lang: str | None) -> str:
    """The document as a self-contained page, in `lang` or the browser's language."""
    tok = i18n.set_request_lang(lang if lang in i18n.LANGS else i18n.request_lang())
    try:
        code = i18n.lang()
        title, sections = privacy() if doc == "privacy" else terms()
        other, other_name = ("en", "English") if code == "es" else ("es", "Español")
        body = "".join(f"<h2>{escape(h)}</h2><ul>{''.join(f'<li>{_link(p)}</li>' for p in ps)}</ul>" for h, ps in sections)
        return (f'<!doctype html><html lang="{code}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{escape(title)} · OpenRun</title><link rel="icon" href="/icon.svg"><style>{CSS}</style></head><body>'
                f'<nav><a href="/">OpenRun</a><a href="/privacy?lang={code}">{escape(_("Privacy policy"))}</a>'
                f'<a href="/terms?lang={code}">{escape(_("Terms of use"))}</a><a href="/{doc}?lang={other}" hreflang="{other}">{other_name}</a></nav>'
                f'<main><h1>{escape(title)}</h1><p class="m">{escape(_("Last updated: {date}", date=UPDATED))}</p>{body}</main></body></html>')
    finally:
        i18n.reset_request_lang(tok)


def _link(text: str) -> str:
    t, url = escape(text), escape(GARMIN_PRIVACY)
    return t.replace(url, f'<a href="{url}" rel="noreferrer">{url}</a>')
