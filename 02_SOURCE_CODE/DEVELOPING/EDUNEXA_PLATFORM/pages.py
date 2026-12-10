# -*- coding: utf-8 -*-
"""Shared HTML shell for the teacher trial pages.

JSON routes stay JSON. HTML routes use this shell. Errors stay JSON so an
unauthenticated client receives the same denial the foundation already used.
"""
from __future__ import annotations

from html import escape

from flask import Request, jsonify

from .errors import AuthorizationError, ConflictError, ValidationError


def wants_json(request: Request) -> bool:
    return bool(request.is_json) or request.path.startswith("/api/")


def prefers_html(request: Request) -> bool:
    """True when the client asks for a page rather than the JSON contract."""
    if request.is_json:
        return False
    html = request.accept_mimetypes["text/html"]
    data = request.accept_mimetypes["application/json"]
    return html > data and html > 0


def presented_token(request: Request) -> str:
    header = request.headers.get("X-EDUNEXA-CSRF", "")
    if header:
        return header
    if request.is_json:
        body = request.get_json(silent=True)
        if isinstance(body, dict) and isinstance(body.get("csrf_token"), str):
            return body["csrf_token"]
        return ""
    return request.form.get("csrf_token", "")


def json_error(error: str, status: int):
    return jsonify({"error": error}), status


def as_json_error(exc: Exception):
    if isinstance(exc, ValidationError):
        return json_error(str(exc), 400)
    if isinstance(exc, ConflictError):
        return json_error(str(exc), 409)
    if isinstance(exc, AuthorizationError):
        return json_error(str(exc), 403)
    raise exc


def shell(title: str, main: str, *, csrf: str | None, mode: str) -> str:
    """Render one page. `main` must already be escaped by the caller."""
    token = (
        '<meta name="csrf-token" content="' + escape(csrf) + '">'
        if csrf
        else ""
    )
    if mode != "teacher":
        links = ""
        if mode == "school" and csrf:
            links = (
                '<a href="/portal">Dashboard</a>'
                '<a href="/portal/school-data">School Data</a>'
                '<a href="/portal/paper-data">Paper Data</a>'
                '<a href="/portal/id-cards">ID Card Data</a>'
                '<a href="/portal/results">Result Data</a>'
                '<a href="/portal/output">Final Output</a>'
                '<a href="/portal/ledger">School Account</a>'
                '<a href="/portal/shipping">Shipping Address</a>'
                '<a href="/portal/production">Production Line</a>'
                '<a href="/account">Account</a>'
                '<form method="post" action="/school-logout">'
                '<input type="hidden" name="csrf_token" value="' + escape(csrf) + '">'
                '<button type="submit">Log out</button></form>'
            )
        return (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            + token + '<title>' + escape(title) + '</title><style>'
            ':root{color-scheme:light}body{margin:0;font-family:Georgia,serif;background:#fff;color:#0a2a6b}'
            'header{background:#0a2a6b;color:#fff;padding:12px 16px;display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;border-bottom:3px solid #d4a017}'
            '.edx-logo{display:block;flex:1;min-width:0;width:100%;height:auto;aspect-ratio:1024 / 382;object-fit:cover;object-position:center;background:#fff;border-radius:12px;border:2px solid #d4a017}'
            'nav{display:flex;flex-wrap:wrap;gap:10px;align-items:center}'
            'nav a,button{color:#0a2a6b;background:#d4a017;border:0;border-radius:14px;min-height:52px;padding:14px 16px;font-size:16px;font-weight:700;text-decoration:none;font-family:inherit;cursor:pointer}'
            'main{max-width:1100px;margin:0 auto;padding:20px}'
            '@media(max-width:5.25in){header{padding:8px;align-items:stretch}nav{width:100%}nav a,button{flex:1 1 42%;text-align:center}main{padding:12px}h1{font-size:22px}.edx-logo{width:100%;max-width:100%;height:auto;aspect-ratio:1024 / 382;object-fit:cover}}'
            '.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}'
            'a.card{display:block;background:#fff;border:1px solid #e6c56a;border-top:4px solid #d4a017;border-radius:12px;padding:16px;color:#0a2a6b;text-decoration:none;min-height:140px}'
            'a.card.BLOCKED{border-top-color:#0a2a6b}a.card.NOT_IMPLEMENTED{border-top-color:#d4a017}'
            '.badge{display:inline-block;font-family:Arial,sans-serif;font-size:12px;letter-spacing:.04em;padding:3px 8px;border-radius:99px;background:#eef2f7}'
            'form.stack label{display:block;font-weight:bold;margin-top:12px}'
            'form.stack input,form.stack select,form.stack button{box-sizing:border-box;width:100%;max-width:420px;padding:10px;margin-top:6px;font:inherit}'
            '.note{background:#fff;border:1px solid #e6c56a;border-radius:12px;padding:16px}'
            '.error{background:#fff;color:#0a2a6b;border:1px solid #d4a017;padding:10px;border-radius:8px}.empty{color:#0a2a6b}ul.clean{padding-left:18px}'
            'form.stack button{background:#0a2a6b;color:#fff;border:2px solid #d4a017;border-radius:14px;min-height:52px;font-weight:700}'
            '</style></head><body><header><img class="edx-logo" src="/brand/edunexa-logo.jpg" alt="EDUNEXA"><nav>' + links + '</nav></header>'
            '<main><h1>' + escape(title) + '</h1>' + main + '</main></body></html>'
        )
    def ico(path: str) -> str:
        return '<span class="edx-ico"><svg viewBox="0 0 24 24">' + path + '</svg></span>'
    links = ""
    if csrf:
        links = (
            '<a href="/">' + ico('<path d="M4 11 12 4l8 7"/><path d="M6 10.5V20h12v-9.5"/>') + 'Home</a>'
            '<a href="/paper">' + ico('<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v6h5M9 13h6M9 17h6"/>') + 'Paper</a>'
            '<a href="/admin/subjects">' + ico('<path d="M4 5h14a2 2 0 0 1 2 2v12H6a2 2 0 0 0-2 2z"/><path d="M4 5v14"/>') + 'Subjects</a>'
            '<a href="/admin/schools">' + ico('<path d="M3 10 12 4l9 6"/><path d="M6 10v8h12v-8M10 18v-4h4v4"/>') + 'Schools</a>'
            '<a href="/admin/school-register">' + ico('<path d="M8 3h8v4H8z"/><path d="M6 6h12v15H6zM9 12h6M9 16h6"/>') + 'School register</a>'
            '<a href="/account">' + ico('<circle cx="12" cy="8" r="3"/><path d="M5 19c1.5-3 3.5-4.5 7-4.5S17.5 16 19 19"/>') + 'Account</a>'
            '<form method="post" action="/logout">'
            '<input type="hidden" name="csrf_token" value="' + escape(csrf) + '">'
            '<button type="submit">' + ico('<path d="M10 7V5H5v14h5v-2"/><path d="M10 12h9M16 8l4 4-4 4"/>') + 'Log out</button></form>'
        )
    css = (
        ':root{color-scheme:light}body{margin:0;font-family:Georgia,serif;background:#f4f7fb;color:#172033}'
        'a.card{display:block;background:#fff;border:1px solid #e6c56a;border-top:4px solid #d4a017;border-radius:12px;padding:16px;color:#0a2a6b;text-decoration:none;min-height:140px}'
        'a.card.BLOCKED{border-top-color:#0a2a6b}a.card.NOT_IMPLEMENTED{border-top-color:#d4a017}'
        '.badge{display:inline-block;font-family:Arial,sans-serif;font-size:12px;letter-spacing:.04em;padding:3px 8px;border-radius:99px;background:#eef2f7}'
        'form.stack label{display:block;font-weight:bold;margin-top:12px}'
        'form.stack input,form.stack select,form.stack button{box-sizing:border-box;width:100%;max-width:420px;padding:10px;margin-top:6px;font:inherit}'
        '.note{background:#fff;border:1px solid #e6c56a;border-radius:12px;padding:16px}.error{background:#fff;color:#0a2a6b;border:1px solid #d4a017;padding:10px;border-radius:8px}.empty{color:#0a2a6b}ul.clean{padding-left:18px}'
        'form.stack button{background:#0a2a6b;color:#fff;border:2px solid #d4a017;border-radius:14px;min-height:52px;font-weight:700;cursor:pointer}'
        'body.edx-teacher{margin:0;background:#fff;color:#0a2a6b;font-family:Segoe UI,Arial,sans-serif}'
        'body.edx-teacher *{box-sizing:border-box}'
        'body.edx-teacher .edx-app{display:grid;grid-template-columns:272px minmax(0,1fr);min-height:100vh}'
        'body.edx-teacher .edx-side{position:relative;overflow:hidden;color:#fff;padding:18px 14px 18px;display:flex;flex-direction:column;gap:14px;background:linear-gradient(180deg,#071e52,#0a2a6b 55%,#123a86)}'
        'body.edx-teacher .edx-side-gold{position:absolute;left:-10px;right:-20px;bottom:0;width:120%;height:140px;pointer-events:none}'
        'body.edx-teacher .edx-brand{position:relative;z-index:1;background:#fff;color:#0c2f6e;border-radius:18px;padding:0;overflow:hidden;text-align:center;box-shadow:0 10px 22px rgba(0,0,0,.18)}'
        'body.edx-teacher .edx-brand-row{display:flex;align-items:center;gap:8px;text-align:left}'
        'body.edx-teacher .edx-e{width:46px;height:46px;flex:none}'
        'body.edx-teacher .edx-name{font-weight:900;font-size:22px;letter-spacing:-.6px;line-height:1}'
        'body.edx-teacher .edx-name span{color:#e0a31a}'
        'body.edx-teacher .edx-brand small{display:block;margin-top:3px;font-size:8px;letter-spacing:.12em;font-weight:800}'
        'body.edx-teacher .edx-pill{display:inline-block;margin-top:8px;background:#0c2f6e;color:#fff;border:1px solid #e6b12a;border-radius:999px;padding:4px 8px;font-size:9px;font-weight:700}'
        'body.edx-teacher .edx-nav{position:relative;z-index:1;display:flex;flex-direction:column;gap:2px;flex:1}'
        'body.edx-teacher .edx-nav a,body.edx-teacher .edx-nav button{display:flex;align-items:center;gap:12px;width:100%;min-height:56px;color:#f4f8ff;background:transparent;border:0;border-radius:16px;padding:14px 14px;text-decoration:none;font:inherit;font-size:16px;font-weight:700;cursor:pointer;text-align:left}'
        'body.edx-teacher .edx-nav a+a{box-shadow:inset 0 1px 0 rgba(255,255,255,.08)}'
        'body.edx-teacher .edx-nav a[aria-current="page"]{background:linear-gradient(180deg,#fff1b8,#f0be3a 55%,#e3a516);color:#1d2b4a;box-shadow:0 8px 16px rgba(0,0,0,.18)}'
        'body.edx-teacher .edx-ico{width:22px;height:22px;display:inline-grid;place-items:center;flex:none}'
        'body.edx-teacher .edx-ico svg{width:20px;height:20px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}'
        'body.edx-teacher .edx-nav form{margin-top:auto;position:relative;z-index:1}'
        'body.edx-teacher .edx-content{min-width:0;background:#fff}'
        'body.edx-teacher .edx-top{position:relative;overflow:hidden;min-height:112px;display:flex;justify-content:space-between;align-items:center;gap:16px;padding:14px 22px;background:#fff;border-bottom:3px solid #d4a017}'
        'body.edx-teacher .edx-swoosh{position:absolute;right:0;top:0;width:min(560px,58%);height:100%;pointer-events:none}'
        'body.edx-teacher .edx-lockup{position:relative;z-index:1;display:flex;align-items:center;gap:12px;min-width:0}'
        'body.edx-teacher .edx-e.lg{width:74px;height:74px}'
        'body.edx-teacher .edx-word{margin:0;font-size:40px;font-weight:900;letter-spacing:-1.5px;line-height:.9;color:#12356f}'
        'body.edx-teacher .edx-word span{color:#e0a31a}'
        'body.edx-teacher .edx-rule{width:2px;align-self:stretch;background:#d7e1ee}'
        'body.edx-teacher .edx-sub{margin:0;letter-spacing:.16em;font-size:12px;font-weight:800;color:#17315f}'
        'body.edx-teacher .edx-tag{display:inline-block;margin-top:8px;background:#0c2f6e;color:#fff;border-radius:999px;padding:5px 12px;font-size:12px;font-weight:700;border:1px solid #e6b12a}'
        'body.edx-teacher .edx-profile{position:relative;z-index:1;display:flex;align-items:center;gap:10px}'
        'body.edx-teacher .edx-bell{width:46px;height:46px;border-radius:50%;background:#fff;display:grid;place-items:center;box-shadow:0 6px 14px rgba(10,35,80,.12);position:relative}'
        'body.edx-teacher .edx-bell svg{width:22px;height:22px;stroke:#12315f;fill:none;stroke-width:1.8}'
        'body.edx-teacher .edx-bell i{position:absolute;width:8px;height:8px;border-radius:50%;background:#e23b48;top:10px;right:11px}'
        'body.edx-teacher .edx-user{display:flex;align-items:center;gap:8px;background:#fff;border-radius:999px;padding:5px 12px 5px 5px;box-shadow:0 6px 14px rgba(10,35,80,.12)}'
        'body.edx-teacher .edx-avatar{width:36px;height:36px;border-radius:50%;background:#12386f;color:#fff;display:grid;place-items:center}'
        'body.edx-teacher .edx-avatar svg{width:20px;height:20px;stroke:#fff;fill:none;stroke-width:1.8}'
        'body.edx-teacher .edx-user strong,body.edx-teacher .edx-user small{display:block;line-height:1.15}'
        'body.edx-teacher .edx-user strong{font-size:13px;color:#102c5b}body.edx-teacher .edx-user small{color:#60789b;font-size:11px}'
        'body.edx-teacher main{max-width:none;margin:0;padding:16px 26px 32px}'
        'body.edx-teacher .edx-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}'
        'body.edx-teacher .edx-heading{display:flex;align-items:center;gap:12px}'
        'body.edx-teacher .edx-hicon{width:48px;height:48px;border-radius:14px;display:grid;place-items:center;background:linear-gradient(160deg,#1d4e98,#0b2d68);box-shadow:0 8px 16px rgba(11,45,104,.18)}'
        'body.edx-teacher .edx-hicon svg{width:26px;height:26px;stroke:#fff;fill:none;stroke-width:1.8}'
        'body.edx-teacher main h1{margin:0;font-size:32px;letter-spacing:-.4px;color:#102a56}'
        'body.edx-teacher .edx-underline{display:block;width:92px;height:4px;margin-top:6px;border-radius:99px;background:linear-gradient(90deg,#e6b12a,#ffe7a3)}'
        'body.edx-teacher .edx-cap{width:220px;height:120px;flex:none}'
        'body.edx-teacher .edx-intro{max-width:760px;margin:8px 0 16px;color:#3d567c;font-size:14px;line-height:1.45}'
        'body.edx-teacher .edx-stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin:0 0 16px}'
        'body.edx-teacher .edx-stat{display:flex;align-items:center;gap:14px;min-height:92px;padding:14px 18px;border-radius:18px;position:relative;overflow:hidden;box-shadow:0 8px 18px rgba(16,42,88,.06)}'
        'body.edx-teacher .edx-stat.dev{background:linear-gradient(100deg,#f8fbff,#d9edff)}'
        'body.edx-teacher .edx-stat.todo{background:linear-gradient(100deg,#fffaf1,#ffe3ae)}'
        'body.edx-teacher .edx-stat.blocked{background:linear-gradient(100deg,#fff7f8,#ffd5de)}'
        'body.edx-teacher .edx-stat:after{content:"";position:absolute;right:-24px;bottom:-36px;width:150px;height:78px;border-radius:50%;background:rgba(255,255,255,.45)}'
        'body.edx-teacher .edx-stat i{width:54px;height:54px;border-radius:50%;display:grid;place-items:center;flex:none;position:relative;z-index:1;background:#e7f3ff;color:#0d5eae}'
        'body.edx-teacher .edx-stat.todo i{background:#fff3d2;color:#c78400}body.edx-teacher .edx-stat.blocked i{background:#ffe4e8;color:#d1263c}'
        'body.edx-teacher .edx-stat svg{width:26px;height:26px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}'
        'body.edx-teacher .edx-stat b{display:block;font-size:34px;line-height:1;color:#102a56;position:relative;z-index:1}'
        'body.edx-teacher .edx-stat span{display:block;margin-top:3px;font-weight:700;color:#243e66;position:relative;z-index:1}'
        'body.edx-teacher .edx-tools{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:16px}'
        'body.edx-teacher .edx-search{position:relative;flex:1 1 260px}'
        'body.edx-teacher .edx-search svg{position:absolute;left:14px;top:50%;width:18px;height:18px;transform:translateY(-50%);stroke:#244c7d;fill:none;stroke-width:2}'
        'body.edx-teacher .edx-search input{width:100%;height:48px;border:1px solid #d5e0ee;border-radius:14px;padding:0 14px 0 42px;background:#fff;color:#102c5b}'
        'body.edx-teacher .edx-filters{display:flex;gap:8px;flex-wrap:wrap}'
        'body.edx-teacher .edx-filter{border:1px solid #d5e0ee;background:#fff;color:#17345f;border-radius:999px;padding:10px 16px;font-weight:800;cursor:pointer}'
        'body.edx-teacher .edx-filter.active{background:linear-gradient(180deg,#1a3f86,#0c2b66);color:#fff;border:2px solid #e6b12a}'
        'body.edx-teacher .edx-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}'
        'body.edx-teacher .edx-card{display:grid;grid-template-columns:74px minmax(0,1fr) 32px;gap:10px;align-items:center;min-height:132px;background:linear-gradient(180deg,#fff,#fbfdff);border:1px solid #e1eaf5;border-radius:18px;padding:14px;text-decoration:none;color:inherit;position:relative;overflow:hidden;box-shadow:0 10px 22px rgba(16,42,88,.06)}'
        'body.edx-teacher .edx-card:hover{transform:translateY(-2px);border-color:#b9d0ea}'
        'body.edx-teacher .edx-card:after{content:"";position:absolute;right:-34px;bottom:-46px;width:150px;height:74px;border-radius:80px;border:9px solid rgba(214,164,36,.95);border-left-color:transparent;border-top-color:transparent;transform:rotate(-16deg);pointer-events:none}'
        'body.edx-teacher .edx-art{width:68px;height:68px;position:relative;z-index:1}'
        'body.edx-teacher .edx-copy{min-width:0;position:relative;z-index:1}'
        'body.edx-teacher .edx-copy strong,body.edx-teacher .edx-copy em{display:block}'
        'body.edx-teacher .edx-copy strong{color:#102a56;font-style:normal;font-size:16px}'
        'body.edx-teacher .edx-copy em{color:#3d567c;font-style:normal;font-size:13px;margin:3px 0 8px;line-height:1.35}'
        'body.edx-teacher .edx-badge{display:inline-flex;border-radius:999px;padding:4px 10px;font-size:11px;font-weight:800;background:#e7edf5;color:#52647c}'
        'body.edx-teacher .edx-badge.dev{background:#d7ebff;color:#0a5eae}body.edx-teacher .edx-badge.blocked{background:#ffe1e6;color:#b42336}'
        'body.edx-teacher .edx-arrow{width:30px;height:30px;border-radius:50%;display:grid;place-items:center;border:1px solid #d5e0ee;background:#fff;color:#17345f;position:relative;z-index:1}'
        'body.edx-teacher .edx-card[hidden]{display:none}'
        '@media (max-width:1100px){body.edx-teacher .edx-grid,body.edx-teacher .edx-stats{grid-template-columns:repeat(2,minmax(0,1fr))}body.edx-teacher .edx-word{font-size:30px}body.edx-teacher .edx-cap{width:150px;height:84px}}'
        'body.edx-teacher .edx-logo,body.edx-teacher .edx-logo-bar{display:block;width:100%;height:auto;aspect-ratio:1024 / 382;object-fit:cover;object-position:center;background:#fff;border-radius:12px}'
        'body.edx-teacher .edx-lockup{flex:1;min-width:0}'
        '@media (max-width:760px){body.edx-teacher .edx-app{display:block}body.edx-teacher .edx-grid,body.edx-teacher .edx-stats{grid-template-columns:1fr}body.edx-teacher .edx-nav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}body.edx-teacher .edx-nav form{grid-column:1 / -1}body.edx-teacher .edx-rule,body.edx-teacher .edx-cap,body.edx-teacher .edx-sub,body.edx-teacher .edx-logo-bar,body.edx-teacher .edx-swoosh{display:none}body.edx-teacher .edx-side{height:auto;min-height:0;position:relative}body.edx-teacher main h1{font-size:24px}body.edx-teacher main{padding:12px}}'
        '@media (max-width:5.25in){body.edx-teacher .edx-logo,body.edx-teacher .edx-logo-bar{width:100%;max-width:100%;height:auto;aspect-ratio:1024 / 382;object-fit:cover;margin:0}body.edx-teacher .edx-nav{grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}body.edx-teacher .edx-nav a,body.edx-teacher .edx-nav button{min-height:56px;padding:12px 10px;font-size:15px;justify-content:flex-start}body.edx-teacher .edx-top{min-height:0;padding:8px 10px}body.edx-teacher main h1{font-size:22px}}'
    )
    page = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        + token + '<title>' + escape(title) + '</title><style>' + css + '</style></head>'
        '<body class="edx-teacher edx-advanced"><div class="edx-app"><aside class="edx-side">'
        '<div class="edx-brand"><img class="edx-logo" src="/brand/edunexa-logo.jpg" alt="EDUNEXA Education Technology Platform"></div>'
        '<nav class="edx-nav" aria-label="Main navigation">' + links + '</nav>'
        '<svg class="edx-side-gold" viewBox="0 0 300 150" preserveAspectRatio="none" aria-hidden="true">'
        '<path d="M-10 110C70 40 150 150 320 70L320 160H-10Z" fill="#0a2f73"/>'
        '<path d="M-10 118C80 70 160 140 320 86" fill="none" stroke="#e7b42e" stroke-width="8"/>'
        '<path d="M40 128C120 96 190 150 320 102" fill="none" stroke="#f6de8a" stroke-width="3"/></svg>'
        '</aside><div class="edx-content"><header class="edx-top"><div class="edx-lockup">'
        '<img class="edx-logo edx-logo-bar" src="/brand/edunexa-logo.jpg" alt=""></div>'
        '<div class="edx-profile"><span class="edx-bell" aria-hidden="true">'
        '<svg viewBox="0 0 24 24"><path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z"/><path d="M10 19a2 2 0 0 0 4 0"/></svg><i></i></span>'
        '<span class="edx-user"><span class="edx-avatar"><svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.2"/>'
        '<path d="M5.5 19c1.4-3 3.6-4.5 6.5-4.5s5.1 1.5 6.5 4.5"/></svg></span>'
        '<span><strong>Teacher</strong><small>Trial</small></span></span></div>'
        '<svg class="edx-swoosh" viewBox="0 0 640 180" preserveAspectRatio="none" aria-hidden="true">'
        '<path d="M210 0H640V78C520 40 430 8 300 28 250 36 220 18 210 0Z" fill="#0b2f72"/>'
        '<path d="M250 0H640V48C560 18 470 0 390 22 330 38 280 16 250 0Z" fill="#082454"/>'
        '<path d="M230 18C320 46 390 92 500 78 560 70 600 46 640 34" fill="none" stroke="#e6b12a" stroke-width="16" stroke-linecap="round"/>'
        '<path d="M280 34C360 58 430 96 540 84" fill="none" stroke="#f8e7a8" stroke-width="6" stroke-linecap="round"/></svg>'
        '</header><main><div class="edx-head"><div class="edx-heading"><span class="edx-hicon" aria-hidden="true">'
        '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg></span>'
        '<div><h1>' + escape(title) + '</h1><i class="edx-underline"></i></div></div>'
        '<svg class="edx-cap" viewBox="0 0 250 140" aria-hidden="true">'
        '<ellipse cx="92" cy="118" rx="78" ry="8" fill="#d5e2f2"/>'
        '<path d="M28 86h128v22H28z" fill="#16356f"/><path d="M36 78h112v10H36z" fill="#f0c14b"/>'
        '<path d="M24 66h136v14H24z" fill="#1d4c96"/><path d="M48 40h92l8 18H40z" fill="#102a56"/>'
        '<path d="M40 52h128l-18 16H48z" fill="#0c2348"/><path d="M168 46v48" stroke="#e6b12a" stroke-width="4"/>'
        '<circle cx="168" cy="98" r="7" fill="#e6b12a"/>'
        '<path d="M188 78c8-18 22-28 36-28 4 18-2 34-14 44-8 6-16 8-22 8 2-8 2-16 0-24z" fill="#2f9b4a"/>'
        '<path d="M214 70c10-8 20-8 28 2-10 6-18 8-28 6z" fill="#47c15d"/>'
        '<rect x="196" y="96" width="28" height="20" rx="8" fill="#f7f9fc" stroke="#d5deea"/></svg></div>'
        + main + '</main></div></div><script>(function(){var path=location.pathname||"/";'
        'if(path.length>1&&path.charAt(path.length-1)==="/")path=path.slice(0,-1);'
        'var links=document.querySelectorAll(".edx-nav a");'
        'for(var i=0;i<links.length;i++){if(links[i].getAttribute("href")===path)links[i].setAttribute("aria-current","page");}'
        '})();</script></body></html>'
    )
    return page
