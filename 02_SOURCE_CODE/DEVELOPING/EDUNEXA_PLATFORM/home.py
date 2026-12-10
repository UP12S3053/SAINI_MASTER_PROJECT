# -*- coding: utf-8 -*-
"""Teacher home cards.

The ten ids, titles, descriptions, icons, and routes are the route table in
saini_home_desk.ROUTES and the module cards in saini_home.html. No eleventh
card is added. A card status describes this process only. It is not legacy
feature parity.
"""
from __future__ import annotations

from html import escape

from pathlib import Path

from flask import Flask, jsonify, redirect, request, send_file, session

from .auth import require_teacher
from .errors import AuthorizationError
from .logging_setup import log_event
from .pages import json_error, prefers_html, shell

HOME_CARDS: tuple[dict[str, object], ...] = (
    {
        "card_id": "school-master",
        "title": "School Master",
        "description": "Manage school details and masters",
        "icon": "🏫",
        "route": "/school",
        "feature_ids": ("LF-005",),
        "status": "NOT_IMPLEMENTED",
        "detail": "Records-domain directory only. This route does not write the workbook.",
    },
    {
        "card_id": "paper-setter",
        "title": "Paper Setter",
        "description": "Create and manage question papers",
        "icon": "📄",
        "route": "/paper",
        "feature_ids": ("LF-007",),
        "status": "DEVELOPMENT",
        "detail": "Synthetic questions and drafts only. The live question bank and question images are not connected.",
    },
    {
        "card_id": "enrollment",
        "title": "Subject Enrollment Wizard",
        "description": "Manage subject enrollment",
        "icon": "🎓",
        "route": "/admin/subjects",
        "feature_ids": ("LF-013",),
        "status": "DEVELOPMENT",
        "detail": "Creates a DRAFT enrollment in memory. It is not activated and it does not write a live database.",
    },
    {
        "card_id": "delivery",
        "title": "Saini Delivery Queue",
        "description": "Track and manage deliveries",
        "icon": "🚚",
        "route": "/saini-queue",
        "feature_ids": ("LF-019",),
        "status": "NOT_IMPLEMENTED",
        "detail": "Delivery and payment records are not implemented in this batch.",
    },
    {
        "card_id": "registration",
        "title": "School Registration",
        "description": "Register new schools",
        "icon": "📝",
        "route": "/admin/schools",
        "feature_ids": ("LF-014",),
        "status": "DEVELOPMENT",
        "detail": "Creates a DRAFT school in the common school database. A teacher activates portal entry. The password hash is stored and is never returned.",
    },
    {
        "card_id": "portal",
        "title": "School Portal",
        "description": "Access school resources",
        "icon": "🌐",
        "route": "/school-login",
        "feature_ids": ("LF-015",),
        "status": "DEVELOPMENT",
        "detail": "School login. A DRAFT or inactive school cannot enter. Portal records and ID cards are not available.",
    },
    {
        "card_id": "rates",
        "title": "Paper Rates (SAINI)",
        "description": "Manage paper rates",
        "icon": "₹",
        "route": "/saini/paper-rates",
        "feature_ids": ("LF-020",),
        "status": "NOT_IMPLEMENTED",
        "detail": "Paper rates and billing are not implemented in this batch.",
    },
    {
        "card_id": "documents",
        "title": "Saved Documents",
        "description": "Access saved documents",
        "icon": "📁",
        "route": "/saini/archive",
        "feature_ids": ("LF-021",),
        "status": "NOT_IMPLEMENTED",
        "detail": "The document archive is not implemented in this batch.",
    },
    {
        "card_id": "paper-order",
        "title": "Complete Paper Order",
        "description": "Manage paper orders",
        "icon": "📋",
        "route": "/saini/order",
        "feature_ids": ("LF-018",),
        "status": "NOT_IMPLEMENTED",
        "detail": "Paper orders are not implemented in this batch.",
    },
    {
        "card_id": "id-cards",
        "title": "ID Cards",
        "description": "Create and manage student ID cards",
        "icon": "🪪",
        "route": "/saini/idcard",
        "feature_ids": ("LF-022",),
        "status": "BLOCKED",
        "detail": "The desktop ID-card source is missing. No job is started.",
    },
)

_BY_ROUTE = {str(card["route"]): card for card in HOME_CARDS}
_BY_ID = {str(card["card_id"]): card for card in HOME_CARDS}


def public_card(card: dict[str, object]) -> dict[str, object]:
    return {
        "card_id": card["card_id"],
        "title": card["title"],
        "description": card["description"],
        "icon": card["icon"],
        "route": card["route"],
        "feature_ids": list(card["feature_ids"]),
        "status": card["status"],
        "detail": card["detail"],
    }


def _teacher() -> None:
    require_teacher(session)


_PAGE_COPY = {
    "rates": ("Paper Rates", "Define and manage paper rates (class, subject, quantity)"),
    "documents": ("Saved Documents", "Access and manage all saved files and templates"),
    "paper-order": ("Complete Paper Order", "Create, track and manage complete paper orders"),
    "id-cards": ("ID Cards", "Generate and manage student & staff ID cards"),
}

_ART_KEY = {
    "school-master": "school",
    "paper-setter": "paper",
    "enrollment": "subject",
    "delivery": "truck",
    "registration": "reg",
    "portal": "portal",
    "rates": "coins",
    "documents": "docs",
    "paper-order": "order",
    "id-cards": "idcard",
}


def _icon(path: str) -> str:
    return (
        '<span class="nav-icon" aria-hidden="true"><svg viewBox="0 0 24 24">'
        + path + "</svg></span>"
    )


def _home_main() -> str:
    csrf = str(session.get("edunexa_csrf", ""))
    labels = {
        "DEVELOPMENT": ("dev", "In development"),
        "NOT_IMPLEMENTED": ("todo", "Not started"),
        "BLOCKED": ("blocked", "Blocked"),
    }
    arts = {
        "school": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><path d="M12 44 44 22 76 44v30H12z" fill="#1a4f9c"/><path d="M12 44 44 22 76 44v7L44 31 12 51z" fill="#143e7c"/><rect x="22" y="50" width="12" height="24" rx="1" fill="#f7fbff"/><rect x="38" y="50" width="12" height="24" rx="1" fill="#f7fbff"/><rect x="54" y="50" width="12" height="24" rx="1" fill="#f7fbff"/><rect x="25" y="54" width="6" height="7" fill="#7eb6ff"/><rect x="41" y="54" width="6" height="7" fill="#7eb6ff"/><rect x="57" y="54" width="6" height="7" fill="#7eb6ff"/><path d="M40 14h8v12h-8z" fill="#d4a017"/><circle cx="44" cy="42" r="4.5" fill="#f0c14b"/><rect x="40" y="60" width="8" height="14" rx="1" fill="#0e2f66"/></svg>',
        "paper": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><rect x="16" y="10" width="40" height="54" rx="7" fill="#ffe7a4" stroke="#f0c14b" stroke-width="2"/><path d="M26 26h22M26 35h22M26 44h14" stroke="#1d4e98" stroke-width="3.4" stroke-linecap="round"/><path d="M46 40 72 50 56 74 46 69z" fill="#f2b423"/><path d="M52 48 68 54" stroke="#5a3b00" stroke-width="3.2" stroke-linecap="round"/><circle cx="70" cy="52" r="3.2" fill="#1d4e98"/></svg>',
        "subject": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><path d="M10 60h68v12H10z" fill="#16356f"/><path d="M14 48h60v12H14z" fill="#f0c14b"/><path d="M10 36h68v12H10z" fill="#1d4e98"/><path d="M20 20h48l7 16H13z" fill="#0c2348"/><path d="M16 28h56l-9 12H20z" fill="#12386f"/><path d="M66 16v34" stroke="#e6b12a" stroke-width="4.5" stroke-linecap="round"/><circle cx="66" cy="54" r="5" fill="#e6b12a"/></svg>',
        "truck": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><rect x="6" y="34" width="44" height="24" rx="4" fill="#1d4e98"/><path d="M50 40h16l12 10v8H50z" fill="#16356f"/><rect x="12" y="20" width="16" height="14" rx="2" fill="#f0c14b"/><rect x="30" y="16" width="16" height="18" rx="2" fill="#d4a017"/><circle cx="24" cy="66" r="7" fill="#102a56"/><circle cx="24" cy="66" r="3" fill="#d7e4f5"/><circle cx="64" cy="66" r="7" fill="#102a56"/><circle cx="64" cy="66" r="3" fill="#d7e4f5"/><rect x="56" y="46" width="10" height="7" rx="1.5" fill="#7eb6ff"/></svg>',
        "reg": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><rect x="20" y="16" width="48" height="60" rx="7" fill="#ffe7a4"/><rect x="32" y="8" width="24" height="14" rx="5" fill="#1d4e98"/><circle cx="44" cy="38" r="9" fill="#1d4e98"/><path d="M26 66c2.4-12 9-16 18-16s15.6 4 18 16" fill="#1d4e98"/></svg>',
        "portal": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><rect x="10" y="16" width="68" height="44" rx="7" fill="#12386f"/><circle cx="44" cy="38" r="13" fill="none" stroke="#8ec4ff" stroke-width="3.4"/><path d="M31 38h26M44 25v26" stroke="#8ec4ff" stroke-width="2.8"/><path d="M44 25c7 5 10 9 10 13s-3 8-10 13c-7-5-10-9-10-13s3-8 10-13z" fill="none" stroke="#8ec4ff" stroke-width="2.4"/><rect x="6" y="64" width="76" height="8" rx="3" fill="#9bb6d6"/></svg>',
        "coins": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><ellipse cx="32" cy="60" rx="20" ry="9" fill="#c98a12"/><ellipse cx="32" cy="53" rx="20" ry="9" fill="#f0c14b"/><ellipse cx="56" cy="40" rx="20" ry="9" fill="#c98a12"/><ellipse cx="56" cy="33" rx="20" ry="9" fill="#ffe08a"/><text x="56" y="38" text-anchor="middle" font-size="16" font-family="Arial" font-weight="700" fill="#8a5a00">\u20b9</text></svg>',
        "docs": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><path d="M10 36h26l8 10h34v28H10z" fill="#d4a017"/><path d="M10 30h24l8 10H10z" fill="#ffd15c"/><rect x="30" y="14" width="30" height="24" rx="4" fill="#fff" stroke="#f0c14b" stroke-width="2"/><path d="M36 22h18M36 29h13" stroke="#3d8adf" stroke-width="3" stroke-linecap="round"/></svg>',
        "order": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><path d="M16 22h12l8 14h36l-8 22H32z" fill="#d4a017"/><path d="M20 20h16" stroke="#1d4e98" stroke-width="5" stroke-linecap="round"/><circle cx="38" cy="66" r="7" fill="#1d4e98"/><circle cx="62" cy="66" r="7" fill="#1d4e98"/><circle cx="38" cy="66" r="2.8" fill="#fff"/><circle cx="62" cy="66" r="2.8" fill="#fff"/></svg>',
        "idcard": '<svg viewBox="0 0 88 88"><rect width="88" height="88" rx="24" fill="#ffffff"/><rect x="10" y="22" width="68" height="46" rx="8" fill="#1d4e98"/><rect x="32" y="12" width="24" height="14" rx="4" fill="#e6b12a"/><circle cx="30" cy="44" r="10" fill="#d7ebff"/><circle cx="30" cy="41" r="3.6" fill="#1d4e98"/><path d="M20 54c2.2-6 6-8 10-8s7.8 2 10 8" fill="#1d4e98"/><path d="M46 34h24M46 43h20M46 52h15" stroke="#fff" stroke-width="3.4" stroke-linecap="round"/></svg>',
    }
    gear = '<svg viewBox="0 0 48 48"><path fill="currentColor" fill-rule="evenodd" d="M27.2 4h-6.4l-1.2 5.2a18 18 0 0 0-4 1.7L11.2 8.2 8.2 11.2l2.7 4.4a18 18 0 0 0-1.7 4L4 20.8v6.4l5.2 1.2a18 18 0 0 0 1.7 4l-2.7 4.4 3 3 4.4-2.7a18 18 0 0 0 4 1.7l1.2 5.2h6.4l1.2-5.2a18 18 0 0 0 4-1.7l4.4 2.7 3-3-2.7-4.4a18 18 0 0 0 1.7-4l5.2-1.2v-6.4l-5.2-1.2a18 18 0 0 0-1.7-4l2.7-4.4-3-3-4.4 2.7a18 18 0 0 0-4-1.7zM24 17.5a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13z"/></svg>'
    layers = '<svg viewBox="0 0 48 48"><path fill="currentColor" d="M24 6 44 16 24 26 4 16z"/><path fill="currentColor" opacity=".72" d="M8 22 24 30 40 22v6L24 36 8 28z"/><path fill="currentColor" opacity=".45" d="M8 31 24 39 40 31v6L24 45 8 37z"/></svg>'
    lock = '<svg viewBox="0 0 48 48"><path fill="currentColor" d="M16 22v-4a8 8 0 0 1 16 0v4h-5v-4a3 3 0 0 0-6 0v4z"/><rect x="12" y="22" width="24" height="18" rx="4" fill="currentColor"/><circle cx="24" cy="31" r="2.6" fill="#fff"/></svg>'
    counts = {"dev": 0, "todo": 0, "blocked": 0}
    cards = []
    for card in HOME_CARDS:
        status = str(card["status"])
        bucket, label = labels.get(status, ("", status))
        if bucket:
            counts[bucket] = counts[bucket] + 1
        card_id = str(card["card_id"])
        title, description = _PAGE_COPY.get(card_id, (str(card["title"]), str(card["description"])))
        art = arts.get(_ART_KEY.get(card_id, ""), escape(str(card["icon"])))
        cards.append(
            '<a class="module" data-module="' + escape(card_id) + '" '
            'data-status="' + escape(bucket or status) + '" data-name="' + escape(title) + '" '
            'href="' + escape(str(card["route"])) + '">'
            '<div class="module-art" aria-hidden="true">' + art + "</div>"
            '<div class="module-copy"><h2>' + escape(title) + "</h2><p>" + escape(description) + "</p>"
            '<span class="badge ' + escape(bucket) + '">' + escape(label) + "</span></div>"
            '<span class="arrow" aria-hidden="true">\u203a</span></a>'
        )
    token = escape(csrf)
    home = _icon('<path d="M4 11 12 4l8 7"/><path d="M6 10.5V20h12v-9.5"/>')
    paper = _icon('<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v6h5M9 13h6M9 17h6"/>')
    subjects = _icon('<path d="M4 5h14a2 2 0 0 1 2 2v12H6a2 2 0 0 0-2 2z"/><path d="M4 5v14"/>')
    schools = _icon('<path d="M3 10 12 4l9 6"/><path d="M6 10v8h12v-8M10 18v-4h4v4"/>')
    account = _icon('<circle cx="12" cy="8" r="3"/><path d="M5 19c1.5-3 3.5-4.5 7-4.5S17.5 16 19 19"/>')
    leave = _icon('<path d="M10 7V5H5v14h5v-2"/><path d="M10 12h9M16 8l4 4-4 4"/>')
    logo = '<img class="logo" src="/brand/edunexa-logo.jpg" alt="EDUNEXA Education Technology Platform">'
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
        '<meta name="theme-color" content="#08295f">'
        '<meta name="csrf-token" content="' + token + '">'
        "<title>EDUNEXA | System Modules</title><style>" + _HOME_CSS + "</style></head><body>"
        '<div class="app"><aside class="sidebar">'
        '<div class="brand-card" aria-label="EDUNEXA brand">' + logo + "</div>"
        '<nav class="nav" aria-label="Main navigation">'
        '<a class="active" href="/" aria-current="page">' + home + "Home</a>"
        '<a href="/paper">' + paper + "Paper</a>"
        '<a href="/admin/subjects">' + subjects + "Subjects</a>"
        '<a href="/admin/schools">' + schools + "Schools</a>"
        '<a href="/account">' + account + "Account</a></nav>"
        '<form class="sidebar-bottom" method="post" action="/logout">'
        '<input type="hidden" name="csrf_token" value="' + token + '">'
        '<button class="logout" type="submit">' + leave + "Log out</button></form>"
        '<svg class="side-gold" viewBox="0 0 300 150" preserveAspectRatio="none" aria-hidden="true">'
        '<path d="M-10 110C70 40 150 150 320 70L320 160H-10Z" fill="#0a2f73"/>'
        '<path d="M-10 118C80 70 160 140 320 86" fill="none" stroke="#e7b42e" stroke-width="8"/>'
        '<path d="M40 128C120 96 190 150 320 102" fill="none" stroke="#f6de8a" stroke-width="3"/></svg>'
        '</aside><main class="main" id="home"><header class="topbar"><div class="top-brand">'
        + logo.replace('class="logo"', 'class="logo logo-bar"', 1) + "</div>"
        '<div class="profile"><button class="icon-button" type="button" aria-label="Notifications">'
        '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z"/>'
        '<path d="M10 19a2 2 0 0 0 4 0"/></svg><i class="dot"></i></button>'
        '<a class="user-pill" href="/account">'
        '<span class="avatar" aria-hidden="true"><svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.2"/>'
        '<path d="M5.5 19c1.4-3 3.6-4.5 6.5-4.5s5.1 1.5 6.5 4.5"/></svg></span>'
        '<span class="text"><strong>Teacher</strong><small>Trial</small></span>'
        "<span aria-hidden=\"true\">\u2304</span></a></div>"
        '<svg class="top-swoosh" viewBox="0 0 640 180" preserveAspectRatio="none" aria-hidden="true">'
        '<path d="M210 0H640V78C520 40 430 8 300 28 250 36 220 18 210 0Z" fill="#0b2f72"/>'
        '<path d="M250 0H640V48C560 18 470 0 390 22 330 38 280 16 250 0Z" fill="#082454"/>'
        '<path d="M230 18C320 46 390 92 500 78 560 70 600 46 640 34" fill="none" stroke="#e6b12a" stroke-width="16" stroke-linecap="round"/>'
        '<path d="M280 34C360 58 430 96 540 84" fill="none" stroke="#f8e7a8" stroke-width="6" stroke-linecap="round"/></svg>'
        '</header><section class="content-head"><div><div class="heading">'
        '<div class="heading-icon" aria-hidden="true"><svg viewBox="0 0 24 24">'
        '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg></div>'
        "<div><h1>System Modules</h1><div class=\"underline\"></div></div></div>"
        '<p class="intro">Trial desk. A card opens its route. A badge is the status of this process, not a claim that the legacy feature is finished.</p>'
        "</div>"
        '<svg class="cap" viewBox="0 0 250 140" aria-hidden="true">'
        '<ellipse cx="92" cy="118" rx="78" ry="8" fill="#d5e2f2"/>'
        '<path d="M28 86h128v22H28z" fill="#16356f"/><path d="M36 78h112v10H36z" fill="#f0c14b"/>'
        '<path d="M24 66h136v14H24z" fill="#1d4c96"/><path d="M48 40h92l8 18H40z" fill="#102a56"/>'
        '<path d="M40 52h128l-18 16H48z" fill="#0c2348"/><path d="M168 46v48" stroke="#e6b12a" stroke-width="4"/>'
        '<circle cx="168" cy="98" r="7" fill="#e6b12a"/>'
        '<path d="M188 78c8-18 22-28 36-28 4 18-2 34-14 44-8 6-16 8-22 8 2-8 2-16 0-24z" fill="#0a2a6b"/>'
        '<path d="M214 70c10-8 20-8 28 2-10 6-18 8-28 6z" fill="#d4a017"/>'
        '<rect x="196" y="96" width="28" height="20" rx="8" fill="#f7f9fc" stroke="#d5deea"/></svg></section>'
        '<section class="stats" aria-label="Module status summary">'
        '<div class="stat"><div class="stat-icon">' + gear + '</div><div><strong id="devCount">'
        + str(counts["dev"]) + '</strong><span>In development</span></div></div>'
        '<div class="stat"><div class="stat-icon">' + layers + '</div><div><strong id="todoCount">'
        + str(counts["todo"]) + '</strong><span>Not started</span></div></div>'
        '<div class="stat"><div class="stat-icon">' + lock + '</div><div><strong id="blockedCount">'
        + str(counts["blocked"]) + '</strong><span>Blocked</span></div></div></section>'
        '<section class="tools" aria-label="Search and filters"><label class="search">'
        '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.8" cy="10.8" r="6.8"></circle><path d="m16 16 5 5"></path></svg>'
        '<input id="moduleSearch" type="search" placeholder="Search modules..." aria-label="Search modules"></label>'
        '<div class="filters" role="group" aria-label="Filter modules">'
        '<button class="filter active" data-filter="all" type="button">All</button>'
        '<button class="filter" data-filter="dev" type="button">In development</button>'
        '<button class="filter" data-filter="todo" type="button">Not started</button>'
        '<button class="filter" data-filter="blocked" type="button">Blocked</button></div></section>'
        '<section class="grid" id="moduleGrid" aria-label="EDUNEXA modules">' + "".join(cards) + "</section>"
        '<div class="footer-note">EDUNEXA \u2022 Education Technology Platform</div></main></div>'
        "<script>(function(){var search=document.getElementById('moduleSearch');"
        "var cards=Array.prototype.slice.call(document.querySelectorAll('.module'));"
        "var filters=Array.prototype.slice.call(document.querySelectorAll('.filter'));"
        "var current='all';function update(){var q=search.value.trim().toLowerCase();"
        "cards.forEach(function(card){var copy=card.querySelector('p');"
        "var text=(card.getAttribute('data-name')+' '+(copy?copy.textContent:'')).toLowerCase();"
        "var show=text.indexOf(q)!==-1&&(current==='all'||card.getAttribute('data-status')===current);"
        "card.hidden=!show;});"
        "document.getElementById('devCount').textContent=cards.filter(function(c){return c.getAttribute('data-status')==='dev';}).length;"
        "document.getElementById('todoCount').textContent=cards.filter(function(c){return c.getAttribute('data-status')==='todo';}).length;"
        "document.getElementById('blockedCount').textContent=cards.filter(function(c){return c.getAttribute('data-status')==='blocked';}).length;}"
        "search.addEventListener('input',update);"
        "filters.forEach(function(btn){btn.addEventListener('click',function(){"
        "filters.forEach(function(b){b.classList.toggle('active',b===btn);});"
        "current=btn.getAttribute('data-filter');update();});});update();})();</script>"
        "</body></html>"
    )


_HOME_CSS = """
:root{
  --navy:#0a2a6b; --navy2:#123a86; --blue:#0a2a6b; --sky:#fff;
  --gold:#d4a017; --gold2:#f3d27a; --ink:#0a2a6b; --muted:#0a2a6b;
  --paper:#fff; --line:#e6c56a; --shadow:0 12px 28px rgba(10,42,107,.10);
  --radius:18px;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:#fff;color:var(--navy);font-family:Inter,Segoe UI,Arial,sans-serif}
button,input{font:inherit}
.app{min-height:100vh;display:grid;grid-template-columns:280px minmax(0,1fr)}
.sidebar{
  background:linear-gradient(165deg,#071e52 0%,#0a2a6b 55%,#123a86 100%);
  color:#fff;padding:22px 16px 120px;display:flex;flex-direction:column;gap:26px;
  min-height:100vh;position:sticky;top:0;height:100vh;overflow:hidden;
  border-right:1px solid rgba(255,255,255,.12)
}
.brand-card{background:#fff;border:2px solid var(--gold);border-radius:16px;padding:0;overflow:hidden;text-align:center;color:var(--navy);box-shadow:0 10px 24px rgba(0,0,0,.14);position:relative;z-index:1}
.logo,.logo-bar{display:block;width:100%;height:auto;aspect-ratio:1024 / 382;object-fit:cover;object-position:center}
.logo-bar{height:168px;aspect-ratio:auto}
.top-brand{flex:1;min-width:0;align-self:stretch;display:flex}
:focus-visible{outline:3px solid var(--gold);outline-offset:2px}
.brand-mark{display:flex;align-items:center;justify-content:center;gap:9px}
.brand-emblem{width:70px;height:70px;flex:none;display:grid;place-items:center}
.brand-emblem svg,.top-emblem svg{width:100%;height:100%}
.brand-name{font-weight:900;font-size:22px;letter-spacing:-1.1px;line-height:1;text-align:left}
.brand-name span,.top-brand-name span{color:#d99708}
.brand-sub{font-size:7.5px;letter-spacing:1.2px;font-weight:800;margin-top:4px;text-align:left}
.brand-tag{margin:9px auto 0;background:var(--navy);color:#fff;border:1px solid var(--gold);border-radius:30px;padding:5px 10px;font-size:9px;font-weight:700;max-width:190px}
.nav{display:grid;gap:10px;position:relative;z-index:1}
.nav a{display:flex;align-items:center;gap:14px;color:#eef5ff;text-decoration:none;padding:16px 16px;min-height:58px;border-radius:16px;font-weight:700;font-size:16px;transition:.2s;border:1px solid transparent}
.nav a:hover{background:rgba(255,255,255,.10);border-color:rgba(255,255,255,.12)}
.nav a.active{background:linear-gradient(180deg,#f6e2a4,#d4a017);color:#0a2a6b;border-color:#fff;box-shadow:0 8px 18px rgba(0,0,0,.18);font-weight:800}
.nav-icon{width:28px;height:28px;display:inline-grid;place-items:center;flex:none}
.nav-icon svg{width:28px;height:28px;stroke:currentColor;fill:none;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}
.sidebar-bottom{margin-top:auto;position:relative;z-index:1}
.logout{display:flex;align-items:center;gap:12px;width:100%;min-height:58px;padding:16px;color:#fff;background:transparent;border:1px solid var(--gold);text-decoration:none;font-weight:800;font-size:16px;border-radius:16px;cursor:pointer;text-align:left}
.logout:hover{background:rgba(255,255,255,.1)}
.side-gold{position:absolute;left:0;right:0;bottom:0;width:100%;height:140px;pointer-events:none}
.main{min-width:0;padding:0 28px 34px}
.topbar{min-height:116px;background:#fff;margin:0 -28px 24px;padding:18px 30px;display:flex;align-items:center;justify-content:space-between;gap:20px;border-bottom:3px solid var(--gold);position:relative;overflow:hidden}
.top-swoosh{position:absolute;right:0;top:0;width:min(540px,52%);height:100%;pointer-events:none}
.top-brand{display:flex;align-items:center;gap:16px;position:relative;z-index:1}
.top-emblem{width:92px;height:92px;flex:none;display:grid;place-items:center}
.top-brand-name{font-size:clamp(28px,3.2vw,42px);font-weight:950;letter-spacing:-2px;line-height:1;color:#12356f}
.top-brand-sub{font-size:11px;letter-spacing:2.4px;font-weight:800;margin-top:7px;color:#17315f}
.top-tag{display:inline-block;margin-top:9px;padding:6px 14px;border-radius:30px;background:var(--navy);border:1px solid var(--gold);color:#fff;font-size:11px;font-weight:700}
.profile{display:flex;align-items:center;gap:12px;position:relative;z-index:1}
.icon-button{width:52px;height:52px;border-radius:50%;background:#fff;border:2px solid var(--gold);display:grid;place-items:center;color:var(--navy);box-shadow:0 5px 12px rgba(8,41,95,.08);position:relative;cursor:pointer}
.icon-button svg,.avatar svg{width:24px;height:24px;stroke:currentColor;fill:none;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.dot{position:absolute;width:8px;height:8px;border-radius:50%;background:var(--gold);right:9px;top:8px}
.user-pill{display:flex;align-items:center;gap:10px;min-height:52px;padding:8px 16px 8px 8px;background:#fff;border:1px solid var(--gold);border-radius:40px;box-shadow:0 5px 12px rgba(8,41,95,.08);font-size:15px;color:inherit;text-decoration:none}
.avatar{width:36px;height:36px;border-radius:50%;background:var(--navy);display:grid;place-items:center;color:var(--gold)}
.user-pill strong{display:block;color:#102c5b}.user-pill small{color:var(--muted)}
.content-head{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;margin:8px 0 20px}
.heading{display:flex;align-items:center;gap:14px}
.heading-icon{width:62px;height:62px;border-radius:18px;background:var(--navy);color:var(--gold);display:grid;place-items:center;box-shadow:0 8px 18px rgba(8,41,95,.2);border:2px solid var(--gold)}
.heading-icon svg{width:34px;height:34px;stroke:var(--gold);fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.stat-icon svg{width:36px;height:36px;fill:currentColor;stroke:none}
h1{margin:0;font-size:clamp(25px,2.5vw,34px);letter-spacing:-.8px;color:#09295d}
.underline{height:4px;width:112px;background:linear-gradient(90deg,var(--gold),#ffe08a);border-radius:9px;margin-top:7px}
.intro{margin:8px 0 0;color:var(--navy);font-size:14px;line-height:1.55;max-width:760px}
.cap{width:220px;height:120px;flex:none}
.stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:20px 0}
.stat{background:#fff;border:1px solid var(--gold);border-radius:17px;padding:15px 20px;display:flex;align-items:center;gap:15px;box-shadow:var(--shadow);position:relative;overflow:hidden}
.stat:after{content:"";position:absolute;width:140px;height:80px;border-radius:50%;right:-35px;bottom:-48px;background:rgba(212,160,23,.12)}
.stat-icon{width:66px;height:66px;border-radius:50%;display:grid;place-items:center;background:var(--navy);color:var(--gold);flex:none;position:relative;z-index:1;box-shadow:inset 0 0 0 2px var(--gold)}
.stat:nth-child(2) .stat-icon{background:var(--gold);color:var(--navy)}
.stat:nth-child(3) .stat-icon{background:#fff;color:var(--navy)}
.stat strong{display:block;font-size:34px;line-height:1;color:#09295d;position:relative;z-index:1}
.stat span{display:block;font-size:13px;margin-top:4px;color:#344f76;font-weight:650;position:relative;z-index:1}
.tools{display:flex;align-items:center;gap:12px;margin:18px 0 20px;flex-wrap:wrap}
.search{position:relative;flex:1 1 260px;height:56px;display:block}
.search svg{position:absolute;left:16px;top:18px;width:22px;height:22px;stroke:var(--navy);fill:none;stroke-width:2}
.search input{width:100%;height:56px;border:2px solid var(--gold);border-radius:16px;background:#fff;padding:0 16px 0 48px;color:var(--navy);font-size:16px;outline:none;box-shadow:0 4px 12px rgba(8,41,95,.05)}
.search input:focus{border-color:var(--gold);box-shadow:0 0 0 3px rgba(212,160,23,.28)}
.filters{display:flex;gap:8px;flex-wrap:wrap}
.filter{border:2px solid var(--gold);background:#fff;color:var(--navy);min-height:52px;padding:14px 20px;border-radius:30px;font-weight:800;font-size:15px;cursor:pointer;box-shadow:0 3px 8px rgba(8,41,95,.04)}
.filter.active{background:var(--navy);color:#fff;border-color:var(--gold);box-shadow:0 0 0 2px rgba(212,160,23,.45)}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:15px}
.module{background:#fff;border:1px solid var(--gold);border-radius:18px;padding:16px 14px;display:grid;grid-template-columns:90px minmax(0,1fr) 48px;gap:14px;align-items:center;min-height:164px;box-shadow:0 7px 17px rgba(10,42,107,.08);position:relative;overflow:hidden;text-decoration:none;color:inherit;transition:transform .18s,box-shadow .18s,border-color .18s}
.module:after{content:"";position:absolute;right:-30px;bottom:-43px;width:145px;height:70px;border-radius:50%;border:9px solid var(--gold);border-left-color:transparent;border-top-color:transparent;transform:rotate(-12deg);pointer-events:none}
.module:hover{transform:translateY(-3px);box-shadow:0 13px 25px rgba(10,42,107,.14);border-color:var(--navy)}
.module[hidden]{display:none}
.module-art{width:86px;height:86px;display:grid;place-items:center;z-index:1;filter:drop-shadow(0 8px 10px rgba(16,42,88,.16))}
.module-art svg{width:86px;height:86px;display:block}
.module-copy{min-width:0;z-index:1}
.module h2{font-size:16px;line-height:1.2;margin:0 0 5px;color:#09295d}
.module p{font-size:12.5px;line-height:1.4;margin:0 0 9px;color:var(--navy)}
.badge{display:inline-flex;align-items:center;border-radius:20px;padding:5px 11px;font-size:10px;font-weight:800;white-space:nowrap;background:#fff;color:var(--navy);border:1px solid var(--gold)}
.badge.dev{background:var(--navy);color:#fff;border-color:var(--gold)}
.badge.todo{background:#fff;color:var(--navy);border-color:var(--gold)}
.badge.blocked{background:var(--gold);color:var(--navy);border-color:var(--navy)}
.arrow{width:44px;height:44px;border-radius:50%;background:#fff;border:2px solid var(--gold);display:grid;place-items:center;color:var(--navy);font-size:28px;box-shadow:0 3px 8px rgba(8,41,95,.08);z-index:1}
.footer-note{margin-top:22px;text-align:center;color:var(--navy);font-size:11px}
@media(max-width:1100px){.app{grid-template-columns:215px minmax(0,1fr)}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}.main{padding-left:20px;padding-right:20px}.topbar{margin-left:-20px;margin-right:-20px}.filters{width:100%}.cap{width:150px;height:84px}}
@media(max-width:720px){
 .app{display:block}.sidebar{position:relative;top:auto;height:auto;min-height:0;padding:12px;gap:10px;overflow:hidden}
 .nav{grid-template-columns:1fr 1fr;gap:10px}.nav a{justify-content:flex-start;gap:8px;padding:14px 12px;min-height:60px;font-size:16px;flex-direction:row}
 .nav-icon,.nav-icon svg{width:26px;height:26px}.side-gold,.cap,.top-swoosh,.top-brand{display:none}
 .sidebar-bottom{display:block;margin-top:0}.logout{justify-content:center;min-height:60px;font-size:17px}
 .main{padding:0 12px 24px}.topbar{margin:0 -12px 12px;padding:10px 12px;min-height:0;justify-content:flex-end}
 .profile{gap:10px}.icon-button{width:52px;height:52px}.user-pill{min-height:52px}
 .content-head{margin-top:2px}.intro{font-size:15px}.heading-icon{width:48px;height:48px}.heading-icon svg{width:26px;height:26px}
 h1{font-size:26px}
 .stats{gap:8px;margin:12px 0}.stat{padding:12px 10px;gap:6px;flex-direction:column;align-items:flex-start}.stat-icon{width:44px;height:44px}.stat-icon svg{width:24px;height:24px}.stat strong{font-size:26px}.stat span{font-size:13px;line-height:1.2}
 .tools{gap:10px;flex-direction:column;align-items:stretch}.filters{display:grid;grid-template-columns:1fr;gap:10px;width:100%}.filter{min-height:56px;padding:14px 16px;font-size:16px}
 .search input{height:56px;font-size:16px}
 .grid{grid-template-columns:1fr;gap:12px}.module{min-height:128px;padding:14px;grid-template-columns:72px minmax(0,1fr) 44px}.module-art,.module-art svg{width:68px;height:68px}.module h2{font-size:17px}.module p{font-size:14px}.arrow{width:44px;height:44px}
}
@media(max-width:5.25in){
 body{overflow-x:hidden}
 .brand-card{padding:0}.logo,.logo-bar{width:100%;max-width:100%;height:auto;aspect-ratio:1024 / 382;object-fit:cover}
 .sidebar{padding:10px;gap:10px}
 .nav a{min-height:58px;font-size:15px}
 .logout{min-height:58px;font-size:16px}
 .main{padding:0 10px 20px}
 .filter{width:100%}
 .module{grid-template-columns:68px minmax(0,1fr) 44px}
}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important;transition:none!important}}
"""


def _blocked_main(card: dict[str, object]) -> str:
    csrf = str(session.get("edunexa_csrf", ""))
    status = str(card["status"])
    body = (
        f'<article class="note" data-module="{escape(str(card["card_id"]))}" data-status="{escape(status)}">'
        f'<p class="badge">{escape(status)}</p>'
        f'<p>{escape(str(card["detail"]))}</p>'
        '<p><a href="/">Back to home</a></p></article>'
    )
    return shell(str(card["title"]), body, csrf=csrf, mode="teacher")


def register(app: Flask) -> None:
    logo_file = Path(__file__).with_name("edunexa-logo.jpg")

    @app.get("/brand/edunexa-logo.jpg")
    def brand_logo():
        return send_file(logo_file, mimetype="image/jpeg", max_age=86400)

    @app.get("/")
    def home_page():
        try:
            _teacher()
        except AuthorizationError:
            if prefers_html(request):
                return redirect("/login")
            return json_error("teacher session required", 401)
        return _home_main()

    @app.get("/api/home")
    def home_api():
        try:
            _teacher()
        except AuthorizationError:
            return json_error("teacher session required", 401)
        return jsonify(
            {
                "status": "home",
                "cards": [public_card(card) for card in HOME_CARDS],
                "csrf_token": session.get("edunexa_csrf", ""),
            }
        )

    def blocked(card: dict[str, object]):
        def view():
            try:
                _teacher()
            except AuthorizationError:
                return json_error("teacher session required", 401)
            log_event("card_destination_opened", card_id=str(card["card_id"]), status=str(card["status"]))
            return _blocked_main(card)

        view.__name__ = "card_" + str(card["card_id"]).replace("-", "_")
        return view

    for route, card in _BY_ROUTE.items():
        if card["status"] in {"NOT_IMPLEMENTED", "BLOCKED"}:
            app.add_url_rule(route, view_func=blocked(card))

    @app.post("/logout")
    def logout():
        # The foundation contract clears the session without a second token.
        session.clear()
        log_event("logout")
        return jsonify({"status": "cleared"})
