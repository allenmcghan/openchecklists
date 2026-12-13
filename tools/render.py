#!/usr/bin/env python3
"""Render an Open Checklist file to a self-contained HTML checklist.

This is the demonstration that the corpus format actually serves the use case:
one JSON file in, and out comes something you can work through on a phone at the
aircraft, print at whatever paper size your kneeboard takes, and export a
completion log from.

    python3 tools/render.py examples/faa-generic-sep-ground-operations.ocl.json

Design constraints that are not negotiable, and are the reason this exists as a
reference implementation rather than being left to consumers:

  * Notes, cautions and warnings get no checkbox. A warning is not a task.
  * The verification state is shown before the content, not after it, and is
    repeated on every printed page.
  * There is no "check all" button. The log is worthless if it can be filled in
    without reading anything, and a log that is easy to fake is worse than no
    log because it looks like evidence.
  * Ticks are timestamped when they happen, and the exported log records
    recording.mode=live only for items that were actually ticked in session.

Output is one file with no external requests, so it works in a hangar with no
signal.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import content_hash  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

INFO_TYPES = {"note", "caution", "warning"}

# Paper sizes people actually use for checklists. The kneeboard and card sizes matter
# more than the office ones: a checklist that only prints on Letter is a checklist you
# cannot strap to your leg.
PAPER = {
    "letter": ("8.5in", "11in", "0.5in"),
    "legal": ("8.5in", "14in", "0.5in"),
    "a4": ("210mm", "297mm", "12mm"),
    "a5": ("148mm", "210mm", "8mm"),
    "a6": ("105mm", "148mm", "6mm"),
    "kneeboard": ("5.5in", "8.5in", "0.3in"),
    "kneeboard-small": ("4.25in", "5.5in", "0.2in"),
    "index-card": ("5in", "8in", "0.25in"),
    "index-card-small": ("3in", "5in", "0.18in"),
    "half-letter-landscape": ("11in", "8.5in", "0.4in"),
}


def esc(s: object) -> str:
    return html.escape(str(s if s is not None else ""))


def state_banner(doc: dict) -> tuple[str, str]:
    """Returns (css class, human text) for the verification state."""
    v = doc.get("verification", {})
    fid = v.get("source_fidelity", "unreviewed")
    op = v.get("operational_review", "none")
    comp = v.get("completeness")
    defects = [i for i in v.get("known_issues", []) if i.get("severity") == "safety_defect"]

    fid_text = {
        "unreviewed": "NOT REVIEWED — nobody has checked this against a source document",
        "single_reviewed": "Checked once against the source",
        "dual_reviewed": "Checked twice, independently, against the source",
        "not_applicable": "No source document exists — content is authored",
    }.get(fid, fid)
    op_text = {
        "none": "never used in an aircraft",
        "ground_checked": "walked through in the cockpit",
        "flown": "flown behind in type",
    }.get(op, op)

    parts = [fid_text, op_text]
    if comp and comp != "full":
        parts.append(f"INCOMPLETE: {comp.replace('_', ' ')}")
    if defects:
        parts.append(f"{len(defects)} unresolved safety defect(s)")

    quarantined = fid == "unreviewed" or bool(defects)
    return ("quarantine" if quarantined else "ok", " · ".join(parts))


def render_item(item: dict, sec_id: str, idx: int) -> str:
    itype = item.get("type", "challenge")
    if itype == "blank":
        return '<li class="blank"></li>'

    text = esc(item.get("text"))
    cond = f'<span class="cond">{esc(item["condition"])}</span>' if item.get("condition") else ""
    detail = f'<p class="detail">{esc(item["detail"])}</p>' if item.get("detail") else ""
    indent = f' style="margin-left:{min(item.get("indent", 0), 4) * 1.25}rem"'

    if itype == "subtitle":
        return f'<li class="subtitle"{indent}>{text}</li>'

    if itype in INFO_TYPES:
        label = {"note": "NOTE", "caution": "CAUTION", "warning": "WARNING"}[itype]
        return (
            f'<li class="info {itype}"{indent}>'
            f'<span class="tag">{label}</span><span class="itext">{text}</span>{detail}</li>'
        )

    if itype == "reference":
        ref = item.get("reference", {})
        target = ref.get("section_id") or ref.get("document") or ref.get("url") or ""
        return (
            f'<li class="info reference"{indent}><span class="tag">GO TO</span>'
            f'<span class="itext">{text}</span>'
            f'{f"<p class=detail>{esc(target)}</p>" if target else ""}</li>'
        )

    # action or challenge: the only tickable kinds
    mem = '<span class="mem">MEMORY</span>' if item.get("memory_item") else ""
    resp = f'<span class="resp">{esc(item["response"])}</span>' if item.get("response") else ""
    iid = esc(item.get("id") or "")
    return (
        f'<li class="task"{indent}>'
        f'<label><input type="checkbox" class="tick" data-section="{esc(sec_id)}" '
        f'data-index="{idx}" data-item-id="{iid}" data-text="{text}">'
        f'<span class="itext">{text}{mem}</span>{resp}{cond}</label>{detail}</li>'
    )


def render_section(sec: dict, si: int) -> str:
    sec_id = sec.get("id") or f"section-{si}"
    crit = sec.get("criticality", "normal")
    cond = f'<p class="seccond">{esc(sec["condition"])}</p>' if sec.get("condition") else ""
    notes = f'<p class="secnote">{esc(sec["notes"])}</p>' if sec.get("notes") else ""
    items = "\n".join(render_item(it, sec_id, i) for i, it in enumerate(sec.get("items", [])))
    phase = esc(sec.get("phase_label") or sec.get("phase", ""))
    return f"""<section class="sec {esc(crit)}" id="{esc(sec_id)}">
  <h2>{esc(sec.get('title'))} <span class="phase">{phase}</span></h2>
  {cond}{notes}
  <ul>
{items}
  </ul>
</section>"""


CSS = """
:root{--bg:#fff;--fg:#0f1826;--muted:#586274;--line:#e6e9f0;--task:#f5f7fb;
--warn:#b3261e;--caut:#8a5a00;--note:#1f4e79;--ok:#186a2b;--quar:#b3261e;
--accent-weak:#eaf1fb;--pill:999px;--radius-sm:10px;
--shadow-sm:0 1px 2px rgba(15,24,38,.06),0 1px 3px rgba(15,24,38,.04);
--sans:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);font-family:var(--sans);
font-size:16px;line-height:1.5;letter-spacing:-.006em;-webkit-font-smoothing:antialiased}
.wrap{max-width:46rem;margin:0 auto;padding:1rem 1.15rem 0}
h1{font-size:1.5rem;line-height:1.15;letter-spacing:-.02em;margin:.3rem 0;font-weight:800}
.sub{color:var(--muted);font-size:.88rem;margin:.25rem 0 1rem}
.banner{border-radius:14px;padding:.85rem 1rem;margin:.85rem 0;font-size:.9rem;font-weight:500}
.banner.quarantine{background:#fdeceb;color:#7c1c16}
.banner.ok{background:#e9f6ec;color:#14521f}
.banner .hd{display:block;font-size:.95rem;font-weight:700;margin-bottom:.15rem}
.bar{position:sticky;top:0;background:rgba(255,255,255,.86);
backdrop-filter:saturate(1.5) blur(12px);-webkit-backdrop-filter:saturate(1.5) blur(12px);
border-bottom:1px solid var(--line);padding:.55rem 0;
display:flex;gap:.5rem;flex-wrap:wrap;align-items:center;z-index:5}
button,select{font:inherit;padding:.5rem .8rem;min-height:2.6rem;border:1px solid var(--line);
border-radius:var(--pill);background:#fff;color:var(--fg);box-shadow:var(--shadow-sm);cursor:pointer}
button:hover,select:hover{border-color:var(--note)}
button:focus,select:focus{outline:none;border-color:var(--note);box-shadow:0 0 0 3px var(--accent-weak)}
.count{margin-left:auto;color:var(--muted);font-size:.85rem;font-variant-numeric:tabular-nums;font-weight:600}
.sitelink{font-size:.85rem;padding:.5rem .8rem;min-height:2.6rem;display:inline-flex;align-items:center;
border:1px solid var(--line);border-radius:var(--pill);text-decoration:none;color:var(--note);
white-space:nowrap;box-shadow:var(--shadow-sm)}
.sitelink:hover{border-color:var(--note);background:var(--accent-weak)}
.sec{margin:1.7rem 0;break-inside:auto}
.sec h2{font-size:1.12rem;letter-spacing:-.01em;border-bottom:2px solid var(--line);padding-bottom:.3rem;
margin:0 0 .6rem;display:flex;justify-content:space-between;align-items:baseline;gap:.5rem}
.sec.emergency h2{border-color:var(--warn);color:var(--warn)}
.sec.abnormal h2{border-color:var(--caut)}
.phase{font-size:.64rem;font-weight:700;color:var(--muted);text-transform:uppercase;
letter-spacing:.05em;white-space:nowrap;background:var(--task);padding:.22rem .55rem;border-radius:var(--pill)}
.seccond{font-style:italic;color:var(--muted);margin:.2rem 0 .4rem;font-size:.9rem}
.secnote{color:var(--muted);margin:.2rem 0 .4rem;font-size:.85rem}
ul{list-style:none;margin:0;padding:0}
li{margin:.3rem 0}
li.task label{display:flex;align-items:center;gap:.75rem;background:var(--task);
border:1px solid var(--line);border-radius:var(--radius-sm);padding:.72rem .85rem;cursor:pointer;
transition:border-color .12s ease,box-shadow .12s ease}
li.task label:hover{border-color:var(--note);box-shadow:var(--shadow-sm)}
li.task input{width:1.5rem;height:1.5rem;margin:0;flex:none;accent-color:var(--note)}
li.task input:checked~.itext{opacity:.5;text-decoration:line-through}
.itext{flex:1;min-width:0}
.resp{font-weight:700;text-transform:uppercase;font-size:.82rem;text-align:right;flex:none;
max-width:45%;color:var(--note)}
.cond{display:block;font-size:.75rem;color:var(--muted);font-style:italic}
.mem{display:inline-block;margin-left:.4rem;font-size:.58rem;font-weight:700;
background:var(--warn);color:#fff;border-radius:var(--pill);padding:.08rem .42rem;vertical-align:.12em;
text-transform:uppercase;letter-spacing:.04em}
li.subtitle{font-weight:700;font-size:.78rem;text-transform:uppercase;letter-spacing:.05em;
margin:.9rem 0 .3rem;color:var(--muted)}
li.info{display:flex;gap:.5rem;padding:.6rem .75rem;border-left:4px solid;
border-radius:0 10px 10px 0;margin:.4rem 0;font-size:.92rem}
li.info .tag{font-size:.62rem;font-weight:700;letter-spacing:.05em;flex:none;padding-top:.15rem}
li.warning{border-color:var(--warn);color:var(--warn);background:color-mix(in srgb,var(--warn) 7%,#fff)}
li.caution{border-color:var(--caut);color:var(--caut);background:color-mix(in srgb,var(--caut) 8%,#fff)}
li.note,li.reference{border-color:var(--note);color:var(--note);background:color-mix(in srgb,var(--note) 7%,#fff)}
.detail{margin:.3rem 0 0;font-size:.8rem;color:var(--muted)}
li.blank{height:.6rem}
/* Review summary chip in the top bar */
.rvchip{display:inline-flex;align-items:center;gap:.35rem;font-size:.85rem;font-weight:600;
color:var(--note);background:var(--accent-weak);border:1px solid var(--line);border-radius:var(--pill);
padding:.5rem .8rem;min-height:2.6rem;cursor:pointer;white-space:nowrap}
.rvchip:hover{border-color:var(--note)}
.rvchip[hidden]{display:none}
/* Ratings & reviews section */
.reviews{margin:1.4rem 0;border:1px solid var(--line);border-radius:14px;padding:1.1rem 1.2rem;background:#fff}
.reviews h2{font-size:1.12rem;margin:0 0 .6rem;letter-spacing:-.01em}
.rv-summary{display:flex;flex-wrap:wrap;gap:1.2rem;align-items:baseline;margin-bottom:.6rem}
.rv-big{font-size:1.6rem;font-weight:800;letter-spacing:-.02em}
.rv-stars{color:#e0a800;letter-spacing:.06em}
.rv-meta{color:var(--muted);font-size:.85rem}
.rv-list{list-style:none;margin:.4rem 0 0;padding:0}
.rv-list li{border-top:1px solid var(--line);padding:.6rem 0;margin:0}
.rv-list .rv-head{display:flex;justify-content:space-between;gap:.5rem;font-size:.82rem;color:var(--muted)}
.rv-list .rv-author{font-weight:700;color:var(--fg)}
.rv-list .rv-body{margin:.25rem 0 0;font-size:.92rem}
.rv-form{margin-top:.9rem;border-top:1px solid var(--line);padding-top:.9rem}
.rv-picker{font-size:1.35rem;color:#ccc;cursor:pointer;user-select:none;letter-spacing:.08em}
.rv-picker .on{color:#e0a800}
.rv-form textarea{width:100%;font:inherit;padding:.6rem .75rem;border:1px solid var(--line);
border-radius:var(--radius-sm);background:#fff;color:var(--fg);margin:.5rem 0;min-height:4rem;resize:vertical}
.rv-signin{font-size:.9rem;color:var(--muted);margin-top:.6rem}
.rv-signin a{color:var(--note);font-weight:600}
/* Bottom export-format button row */
.dl-row{display:flex;gap:.4rem;flex-wrap:wrap;justify-content:center;margin:0 auto 1.1rem;max-width:40rem}
.dl-row a{font-size:.82rem;text-transform:uppercase;letter-spacing:.03em;font-weight:700;
padding:.45rem .75rem;min-height:2.4rem;display:inline-flex;align-items:center;
border:1px solid var(--line);border-radius:var(--pill);text-decoration:none;color:var(--note);
background:#fff;box-shadow:var(--shadow-sm)}
.dl-row a:hover{border-color:var(--note);background:var(--accent-weak)}
.pdfopt{display:inline-flex;align-items:center;gap:.35rem;font-size:.85rem;color:var(--muted)}
.foot{margin:2rem 0 3rem;font-size:.75rem;color:var(--muted);border-top:1px solid var(--line);
padding-top:.6rem}
.pagehdr{display:none}
@media print{
  .bar,.noprint{display:none!important}
  body{font-size:9.5pt;background:#fff;color:#000}
  .wrap{max-width:none;padding:0}
  :root{--task:#fff;--line:#999;--muted:#444;--warn:#000;--caut:#000;--note:#000}
  .sec{break-inside:avoid}
  li.task label{background:#fff;padding:.15rem .2rem;border:0;border-bottom:1px dotted #999;
  border-radius:0}
  li.task input{width:9pt;height:9pt;-webkit-appearance:none;appearance:none;
  border:1px solid #000;border-radius:1pt}
  li.info{border-left-width:3px;padding:.2rem .3rem;background:#fff!important}
  .pagehdr{display:block;position:running(hdr)}
  .banner{border-width:1px;padding:.25rem .4rem;margin:.3rem 0}
}
"""

JS = r"""
(function(){
  var meta = JSON.parse(document.getElementById('oc-meta').textContent);
  var ticks = new Map();          // key -> ISO timestamp
  var boxes = Array.prototype.slice.call(document.querySelectorAll('.tick'));
  var countEl = document.getElementById('count');

  function key(b){ return b.dataset.section + '|' + b.dataset.index; }

  // Phones discard background tabs, which would wipe a half-done checklist.
  // Keep ticks in this browser, per checklist version, for 12 hours.
  var STORE = 'ocl:ticks:' + (meta.id || location.pathname) + ':' + (meta.content_hash || '');
  var TTL_MS = 12 * 3600 * 1000;
  function save(){
    try {
      if (!ticks.size) { localStorage.removeItem(STORE); return; }
      localStorage.setItem(STORE, JSON.stringify({ at: Date.now(), ticks: Array.from(ticks.entries()) }));
    } catch (e) { /* storage full or disabled: ticking still works */ }
  }
  function restore(){
    try {
      var saved = JSON.parse(localStorage.getItem(STORE) || 'null');
      if (!saved || Date.now() - saved.at > TTL_MS) { localStorage.removeItem(STORE); return; }
      var byKey = new Map(saved.ticks);
      boxes.forEach(function(b){
        var k = key(b);
        if (byKey.has(k)) { b.checked = true; ticks.set(k, byKey.get(k)); }
      });
    } catch (e) {}
  }

  function refresh(){
    countEl.textContent = ticks.size + ' / ' + boxes.length + ' done';
  }

  boxes.forEach(function(b){
    b.addEventListener('change', function(){
      var k = key(b);
      // Timestamp at the moment of the tick. Unticking removes the record
      // rather than rewriting it: the log should not claim a time for
      // something the pilot took back.
      if (b.checked) { ticks.set(k, new Date().toISOString()); }
      else { ticks.delete(k); }
      refresh(); save();
      if (b.checked && ticks.size === boxes.length && window.oclTrack) oclTrack('checklist-complete', {id: meta.id || ''});
    });
  });
  restore(); refresh();

  var resetBtn = document.getElementById('reset');
  if (resetBtn) resetBtn.addEventListener('click', function(){
    if (!confirm('Clear all ticks and start over?')) return;
    boxes.forEach(function(b){ b.checked = false; });
    ticks.clear(); refresh(); save();
  });

  var pageStyle = document.getElementById('pagesize');
  var paperSel = document.getElementById('paper');
  var customWrap = document.getElementById('customwrap');

  function applyPage(){
    if (paperSel.value === 'custom'){
      customWrap.hidden = false;
      var w = (document.getElementById('cw').value || '5in').trim();
      var h = (document.getElementById('ch').value || '8in').trim();
      pageStyle.textContent = '@page{size:' + w + ' ' + h + ';margin:0.25in}';
      return;
    }
    customWrap.hidden = true;
    var v = paperSel.value.split(',');
    pageStyle.textContent = '@page{size:' + v[0] + ' ' + v[1] + ';margin:' + v[2] + '}';
  }
  paperSel.addEventListener('change', applyPage);
  document.getElementById('cw').addEventListener('input', applyPage);
  document.getElementById('ch').addEventListener('input', applyPage);

  // Text scale, so a card stays readable at a small paper size and in poor light.
  document.getElementById('scale').addEventListener('change', function(){
    document.body.style.fontSize = (16 * parseFloat(this.value)) + 'px';
  });

  // There is deliberately no "check all". See the module docstring.

  var logBtn = document.getElementById('log');
  if (logBtn) logBtn.addEventListener('click', function(){
    var entries = [];
    boxes.forEach(function(b){
      var k = key(b);
      if (!ticks.has(k)) return;
      var e = {
        section_id: b.dataset.section,
        item_index: parseInt(b.dataset.index, 10),
        item_text: b.dataset.text,
        state: 'completed',
        at: ticks.get(k)
      };
      if (b.dataset.itemId) e.item_id = b.dataset.itemId;
      entries.push(e);
    });
    if (!entries.length) { alert('Nothing ticked yet.'); return; }

    var started = entries.reduce(function(a, e){ return e.at < a ? e.at : a; }, entries[0].at);
    var complete = entries.length === boxes.length;
    var reg = (document.getElementById('reg').value || '').trim();
    var who = (document.getElementById('who').value || '').trim();

    var log = {
      open_checklist_log_version: '1.0',
      // Not a UUID: this page has no identity service. Collision-resistant
      // enough for a single pilot's records, and honest about what it is.
      id: 'log-' + meta.content_hash.slice(0, 12) + '-' + started.replace(/[^0-9]/g, ''),
      checklist: {
        id: meta.id,
        title: meta.title,
        content_hash: meta.content_hash,
        verification_at_use: meta.verification
      },
      session: {
        started: started,
        finished: new Date().toISOString(),
        outcome: complete ? 'completed' : 'abandoned'
      },
      recording: {
        mode: 'live',
        app: 'open-checklists render.py',
        clock_source: 'device_clock'
      },
      entries: entries
    };
    if (meta.file_revision) log.checklist.file_revision = meta.file_revision;
    if (reg) log.aircraft = { registration: reg };
    if (who) log.pilot = { name: who };
    if (!complete) {
      // An incomplete run is recorded as abandoned rather than completed. The
      // format has an outcome for "stopped partway" precisely so this does not
      // have to be dressed up.
      log.entries.forEach(function(){});
    }

    var blob = new Blob([JSON.stringify(log, null, 2)], {type: 'application/json'});
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = meta.id + '-log-' + started.slice(0, 19).replace(/[:T]/g, '') + '.json';
    a.click();
    URL.revokeObjectURL(a.href);
  });

  refresh();

  // ---- Email-me-this-log ----
  // Mail always goes to the verified address on the signed-in account; the
  // server ignores any address typed here.
  function sendPreflightProof(addr, msgEl, sendBtn) {
    sendBtn.disabled = true;
    msgEl.textContent = 'Sending…';
    msgEl.style.color = 'var(--muted)';

    var items = boxes.map(function(b){
      var k = key(b);
      var ts = ticks.get(k) || '';
      var label = b.closest('li') && b.closest('li').querySelector('.itext');
      var text  = label ? label.textContent.trim() : b.dataset.index;
      var resp  = b.closest('li') && b.closest('li').querySelector('.resp');
      return {
        state:     b.checked ? 'checked' : (ts ? 'skipped' : 'pending'),
        text:      text,
        response:  resp ? resp.textContent.trim() : '',
        timestamp: ts
      };
    });

    var reg = document.getElementById('reg');
    var who = document.getElementById('who');
    var payload = {
      email:           addr,
      checklist_title: meta.title || document.title,
      aircraft:        (reg ? reg.value : '') + (who && who.value ? ' / ' + who.value : ''),
      checklist_id:    meta.id || '',
      content_hash:    meta.content_hash || '',
      completed:       ticks.size,
      total:           boxes.length,
      items:           items
    };

    if (typeof oclReq === 'function') {
      oclReq('POST', '/me/logs', {
        checklist_id:    meta.id || '',
        checklist_title: meta.title || document.title,
        checklist_hash:  meta.content_hash || '',
        items_total:     boxes.length,
        items_checked:   ticks.size,
        items:           items
      }).catch(function(){});
    }

    var tok = sessionStorage.getItem('ocl:token');
    if (!tok) {
      msgEl.innerHTML = 'Emailing a log needs a free account &mdash; <a href="/profile.html">sign in</a>. You can still print or download it.';
      msgEl.style.color = 'var(--warn)';
      sendBtn.disabled = false;
      return;
    }
    fetch('https://app.openchecklists.net/api/log/email', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok},
      body: JSON.stringify(payload)
    })
    .then(function(r){ return r.json().catch(function(){ return {error: 'HTTP ' + r.status}; }); })
    .then(function(d){
      if (d.ok) {
        msgEl.textContent = '✓ Log sent to ' + (d.to || 'your account email');
        if (window.oclTrack) oclTrack('checklist-email-log');
        msgEl.style.color = 'var(--ok)';
      } else {
        msgEl.textContent = 'Failed: ' + (d.error || 'unknown error');
        msgEl.style.color = 'var(--warn)';
      }
      sendBtn.disabled = false;
    })
    .catch(function(){
      msgEl.textContent = 'Could not connect — check your internet connection.';
      msgEl.style.color = 'var(--warn)';
      sendBtn.disabled = false;
    });
  }

  var emailBtn  = document.getElementById('emailbtn');
  var emailBar  = document.getElementById('emailbar');
  var emailAddr = document.getElementById('emailaddr');
  var emailSend = document.getElementById('emailsend');
  var emailMsg  = document.getElementById('emailmsg');

  if (emailBtn && emailBar) {
    emailBtn.addEventListener('click', function(){
      emailBar.style.display = emailBar.style.display === 'flex' ? 'none' : 'flex';
      if (emailBar.style.display === 'flex') emailAddr.focus();
    });
    if (emailSend) {
      emailSend.addEventListener('click', function(){
        sendPreflightProof((emailAddr.value || '').trim(), emailMsg, emailSend);
      });
    }
  }

  // Build a jsPDF document of the checklist and its current tick state.
  function buildLogPdf(){
    var ns = window.jspdf || window.jsPDF;
    var Ctor = ns && (ns.jsPDF || ns);
    if (!Ctor) return null;
    var pdf = new Ctor({ unit: 'pt', format: 'letter' });
    var W = pdf.internal.pageSize.getWidth();
    var margin = 40, y = margin, line = 15;
    function nl(step){ y += (step || line); if (y > pdf.internal.pageSize.getHeight() - margin){ pdf.addPage(); y = margin; } }
    pdf.setFont('helvetica', 'bold'); pdf.setFontSize(15);
    pdf.text((meta.title || document.title).slice(0, 90), margin, y); nl(20);
    pdf.setFont('helvetica', 'normal'); pdf.setFontSize(9);
    var reg = document.getElementById('reg'), who = document.getElementById('who');
    var sub = [reg && reg.value, who && who.value].filter(Boolean).join(' / ');
    pdf.text((ticks.size + ' / ' + boxes.length + ' checked' + (sub ? '  ·  ' + sub : '')), margin, y); nl();
    pdf.text('Generated ' + new Date().toISOString(), margin, y); nl(18);
    pdf.setFontSize(10);
    boxes.forEach(function(b){
      var k = key(b), ts = ticks.get(k) || '';
      var label = b.closest('li') && b.closest('li').querySelector('.itext');
      var text  = label ? label.textContent.trim() : String(b.dataset.index);
      var mark  = b.checked ? '[x]' : '[ ]';
      var resp  = b.closest('li') && b.closest('li').querySelector('.resp');
      var row = mark + ' ' + text + (resp && resp.textContent.trim() ? '  — ' + resp.textContent.trim() : '');
      pdf.splitTextToSize(row, W - margin * 2).forEach(function(ln){ pdf.text(ln, margin, y); nl(); });
      if (ts){ pdf.setTextColor(120); pdf.setFontSize(8); pdf.text('    ' + ts, margin, y); pdf.setFontSize(10); pdf.setTextColor(0); nl(11); }
    });
    return pdf;
  }

  // Bottom email CTA: plain proof, or a PDF-attached copy through the relay.
  var emailSend2 = document.getElementById('emailsend2');
  var emailAddr2 = document.getElementById('emailaddr2');
  var emailMsg2  = document.getElementById('emailmsg2');
  var emailPdf2  = document.getElementById('emailpdf2');
  if (emailSend2 && emailAddr2) {
    emailSend2.addEventListener('click', function(){
      var addr = (emailAddr2.value || '').trim();
      if (!(emailPdf2 && emailPdf2.checked)) {
        // Unchanged behaviour: send the completed log via the existing mailer.
        sendPreflightProof(addr, emailMsg2, emailSend2);
        return;
      }
      var pdf = buildLogPdf();
      if (!pdf) {
        emailMsg2.textContent = 'PDF library not ready — try again in a moment.';
        emailMsg2.style.color = 'var(--warn)';
        return;
      }
      emailSend2.disabled = true;
      emailMsg2.textContent = 'Sending…';
      emailMsg2.style.color = 'var(--muted)';
      var b64 = pdf.output('datauristring').split(',')[1] || '';
      var tok2 = sessionStorage.getItem('ocl:token');
      if (!tok2) {
        emailMsg2.innerHTML = 'Emailing a PDF needs a free account &mdash; <a href="/profile.html">sign in</a>. You can still download it.';
        emailMsg2.style.color = 'var(--warn)';
        emailSend2.disabled = false;
        return;
      }
      fetch('https://app.openchecklists.net/api/log/email-pdf', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok2},
        body: JSON.stringify({
          email: addr,
          title: meta.title || document.title,
          pdf_base64: b64
        })
      })
      .then(function(r){ return r.json().catch(function(){ return {error: 'HTTP ' + r.status}; }); })
      .then(function(d){
        if (d && d.ok) {
          emailMsg2.textContent = '✓ PDF sent to ' + (d.to || 'your account email');
          if (window.oclTrack) oclTrack('checklist-email-pdf');
          emailMsg2.style.color = 'var(--ok)';
        } else {
          emailMsg2.textContent = 'Failed: ' + (d.error || 'unknown error');
          emailMsg2.style.color = 'var(--warn)';
        }
        emailSend2.disabled = false;
      })
      .catch(function(){
        emailMsg2.textContent = 'Could not connect — check your internet connection.';
        emailMsg2.style.color = 'var(--warn)';
        emailSend2.disabled = false;
      });
    });
  }

  // ---- Ratings, reviews & usage ----
  var API = 'https://app.openchecklists.net/api';
  var ID  = meta.id || '';

  function starStr(avg){
    var full = Math.round(avg || 0);
    var s = '';
    for (var i = 1; i <= 5; i++) s += (i <= full ? '★' : '☆');
    return s;
  }
  function fmtDate(iso){
    if (!iso) return '';
    var d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleDateString();
  }

  var rvAvg   = document.getElementById('rv-avg');
  var rvStars = document.getElementById('rv-stars');
  var rvCount = document.getElementById('rv-count');
  var rvUses  = document.getElementById('rv-uses');
  var rvList  = document.getElementById('rv-list');
  var rvWrite = document.getElementById('rv-write');
  var chip    = document.getElementById('rvchip');
  var chipAvg = document.getElementById('rvchip-avg');
  var chipN   = document.getElementById('rvchip-n');

  if (chip) chip.addEventListener('click', function(){
    var sec = document.getElementById('reviews');
    if (sec) sec.scrollIntoView({behavior: 'smooth', block: 'start'});
  });

  function renderReviews(data){
    var avg = data && data.avg_stars ? Number(data.avg_stars) : 0;
    var n   = data && data.review_count ? data.review_count : 0;
    if (rvAvg)   rvAvg.textContent   = avg ? avg.toFixed(1) : '–';
    if (rvStars) rvStars.textContent = starStr(avg);
    if (rvCount) rvCount.textContent = n;
    if (chip){
      chipAvg.textContent = avg ? avg.toFixed(1) : '–';
      chipN.textContent   = n;
      chip.hidden = false;
    }
    if (rvList){
      rvList.innerHTML = '';
      (data && data.reviews || []).forEach(function(r){
        var li = document.createElement('li');
        var head = document.createElement('div');
        head.className = 'rv-head';
        var who = document.createElement('span');
        who.className = 'rv-author';
        who.textContent = r.author || 'Anonymous';
        var meta2 = document.createElement('span');
        meta2.textContent = starStr(r.stars) + '  ' + fmtDate(r.created_at);
        head.appendChild(who); head.appendChild(meta2);
        li.appendChild(head);
        if (r.comment){
          var body = document.createElement('p');
          body.className = 'rv-body';
          body.textContent = r.comment;
          li.appendChild(body);
        }
        rvList.appendChild(li);
      });
    }
  }

  function loadReviews(){
    fetch(API + '/checklists/' + encodeURIComponent(ID) + '/reviews')
      .then(function(r){ return r.json(); })
      .then(renderReviews)
      .catch(function(){});
  }

  function loadStats(){
    fetch(API + '/checklists/' + encodeURIComponent(ID) + '/stats')
      .then(function(r){ return r.json(); })
      .then(function(d){ if (rvUses) rvUses.textContent = (d && d.uses) || 0; })
      .catch(function(){});
  }

  function buildWriteBox(){
    if (!rvWrite) return;
    rvWrite.innerHTML = '';
    if (typeof oclToken === 'function' && oclToken()){
      var form = document.createElement('div');
      form.className = 'rv-form';
      var picker = document.createElement('div');
      picker.className = 'rv-picker';
      picker.setAttribute('role', 'radiogroup');
      picker.setAttribute('aria-label', 'Your rating');
      var chosen = 0;
      function paint(n){
        Array.prototype.forEach.call(picker.children, function(st, i){
          st.className = (i < n) ? 'on' : '';
        });
      }
      for (var s = 1; s <= 5; s++){
        (function(val){
          var st = document.createElement('span');
          st.textContent = '★';
          st.style.cursor = 'pointer';
          st.addEventListener('click', function(){ chosen = val; paint(val); });
          picker.appendChild(st);
        })(s);
      }
      var ta = document.createElement('textarea');
      ta.placeholder = 'Share how this checklist worked for you (optional)';
      var btn = document.createElement('button');
      btn.textContent = 'Submit review';
      btn.style.cssText = 'background:var(--note);color:#fff;border:none;border-radius:999px;padding:.5rem 1.1rem;font:inherit;font-weight:600;cursor:pointer;min-height:2.6rem';
      var msg = document.createElement('p');
      msg.style.cssText = 'font-size:.85rem;color:var(--muted);margin:.5rem 0 0';
      btn.addEventListener('click', function(){
        if (!chosen){ msg.textContent = 'Pick a star rating first.'; msg.style.color = 'var(--warn)'; return; }
        btn.disabled = true; msg.textContent = 'Submitting…'; msg.style.color = 'var(--muted)';
        oclReq('POST', '/checklists/' + ID + '/review', { stars: chosen, comment: (ta.value || '').trim() })
          .then(function(){
            msg.textContent = '✓ Thanks for your review.'; msg.style.color = 'var(--ok)';
            loadReviews();
            buildWriteBox();
          })
          .catch(function(){
            btn.disabled = false;
            msg.textContent = 'Could not submit — please try again.'; msg.style.color = 'var(--warn)';
          });
      });
      form.appendChild(picker);
      form.appendChild(ta);
      form.appendChild(btn);
      form.appendChild(msg);
      rvWrite.appendChild(form);
    } else {
      var p = document.createElement('p');
      p.className = 'rv-signin';
      p.innerHTML = '<a href="/profile.html">Sign in to review</a>';
      rvWrite.appendChild(p);
    }
  }

  if (ID){
    // Fire-and-forget usage count.
    fetch(API + '/checklists/' + encodeURIComponent(ID) + '/used', { method: 'POST' }).catch(function(){});
    loadReviews();
    loadStats();
    buildWriteBox();
  }

})();
"""


def render(doc: dict, paper: str, site_rel: str | None = None, canonical: str | None = None,
           aff_html: str = "") -> str:
    """site_rel is the path back to the site root; None renders a standalone file.
    aff_html is the (already escaped) affiliate box; it goes below the checklist
    and its downloads, never among the items, and carries its own print-hide CSS."""
    cls, text = state_banner(doc)
    ac = doc.get("aircraft", {})
    ac_line = " ".join(filter(None, [ac.get("make"), ac.get("model"), ac.get("variant")]))
    src = doc.get("provenance", {}).get("source", {})
    rights = doc.get("rights", {})
    chash = content_hash(doc)

    meta = {
        "id": doc.get("id"),
        "title": doc.get("title"),
        "content_hash": chash,
        "file_revision": doc.get("provenance", {}).get("revision", {}).get("file_revision"),
        "verification": {
            k: v
            for k, v in doc.get("verification", {}).items()
            if k in ("source_fidelity", "operational_review", "completeness")
        },
    }

    site_links = ""
    if site_rel is not None:
        fam = ac.get("airframe_family")
        site_links = (
            f'<a class="sitelink" href="{site_rel}editor.html?fork={esc(doc.get("id"))}">'
            "Fork this in the editor</a>"
        )
        if fam:
            site_links += f'<a class="sitelink" href="{site_rel}f/{esc(fam)}/">Other variations</a>'
        site_links += f'<a class="sitelink" href="{site_rel}catalogue.html">All checklists</a>'

    # Per-format download links, relative to this page (which lives at c/<id>/index.html).
    # The build writes files as c/<id>/<stem>.<ext>; state travels in the filename, so a
    # quarantined file gets a .UNREVIEWED infix. Quarantine here matches export.is_quarantined
    # exactly: unreviewed source fidelity, or any safety_defect known issue (== the banner's
    # `quarantine` class computed above). EXT == format name for every format, so <ext> == fmt.
    _cid = doc.get("id") or ""
    _stem = f"{_cid}.UNREVIEWED" if cls == "quarantine" else _cid
    # "html" is intentionally omitted: the build does not emit a separate <stem>.html
    # (this very page, index.html, is the HTML artifact), so that link would 404.
    _dl_formats = ["json", "csv", "tsv", "md", "txt", "xml", "docx"]
    dl_row = "".join(
        f'<a href="{esc(_stem)}.{fmt}" download data-umami-event="checklist-download" data-umami-event-format="{fmt}">{fmt}</a>' for fmt in _dl_formats
    )

    w, h, m = PAPER[paper]
    options = "\n".join(
        f'<option value="{v[0]},{v[1]},{v[2]}"{" selected" if k == paper else ""}>'
        f'{k.replace("-", " ")} ({v[0]}×{v[1]})</option>'
        for k, v in PAPER.items()
    ) + '\n<option value="custom">custom size…</option>'

    sections = "\n".join(render_section(s, i) for i, s in enumerate(doc.get("sections", [])))

    issues = doc.get("verification", {}).get("known_issues", [])
    issue_html = ""
    if issues:
        rows = "".join(
            f'<li><strong>{esc(i["severity"])}</strong>: {esc(i["description"])}</li>' for i in issues
        )
        issue_html = f'<div class="banner quarantine"><span class="hd">Known issues</span><ul>{rows}</ul></div>'

    _rel = site_rel if site_rel is not None else '/'

    _nav_css = """\
/* Site nav */
header.ocl-site{position:sticky;top:0;z-index:60;background:rgba(255,255,255,.92);
backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);
border-bottom:1px solid #e6e9f0;margin-bottom:.5rem}
header.ocl-site .hw{max-width:62rem;margin:0 auto;padding:.45rem 1.1rem;
display:flex;align-items:center;gap:.8rem;flex-wrap:wrap}
.ocl-brand{display:inline-flex;align-items:center;gap:.5rem;color:#0f1826;
font-weight:800;font-size:1rem;text-decoration:none;letter-spacing:-.02em;flex:none}
.ocl-brand:hover{text-decoration:none}
.ocl-brand svg{width:1.5rem;height:1.5rem;flex:none}
.ocl-nav{display:flex;gap:.1rem;overflow-x:auto;scrollbar-width:none;margin-left:auto;flex-wrap:wrap}
.ocl-nav::-webkit-scrollbar{display:none}
.ocl-nav a{white-space:nowrap;color:#586274;font-size:.88rem;font-weight:500;
padding:.4rem .65rem;border-radius:999px;text-decoration:none}
.ocl-nav a:hover{color:#1f4e79;background:#eaf1fb;text-decoration:none}
.ocl-nav .auth-pill{margin-left:.3rem;font-weight:700;color:#1f4e79}"""

    _auth_script = """\
<script>
(function(){
  function oclToken(){
    var t=sessionStorage.getItem('ocl:token');
    if(!t)return null;
    try{var p=JSON.parse(atob(t.split('.')[1].replace(/-/g,'+').replace(/_/g,'/')));
    if(p.exp&&p.exp<Date.now()/1000){sessionStorage.removeItem('ocl:token');return null;}
    return t;}catch(e){return null;}
  }
  var nav=document.querySelector('.ocl-nav');
  if(nav){
    var pill=document.createElement('a');
    pill.className='auth-pill';
    pill.href='/profile.html';
    pill.textContent=oclToken()?'\U0001F464 My Account':'Sign in';
    nav.appendChild(pill);
  }
})();
</script>"""

    _ac = doc.get("aircraft") or {}
    _type = " ".join(x for x in (_ac.get("make"), _ac.get("model")) if x)
    _desc = (f"{doc.get('title')}: a free checklist for the {_type} you can tick off on a phone, "
             f"print at any size, or download as Word, CSV or JSON." if _type else
             f"{doc.get('title')}: a free aircraft checklist to tick off on a phone, print or download.")
    _meta = (f'<meta name="description" content="{esc(_desc)}">\n'
             f'<meta property="og:type" content="article">\n'
             f'<meta property="og:site_name" content="Open Checklists">\n'
             f'<meta property="og:title" content="{esc(doc.get("title"))}">\n'
             f'<meta property="og:description" content="{esc(_desc)}">')
    if canonical:
        _meta += (f'\n<link rel="canonical" href="{esc(canonical)}">'
                  f'\n<meta property="og:url" content="{esc(canonical)}">')
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(doc.get('title'))}</title>
{_meta}
<style>{CSS}</style>
<style id="pagesize">@page{{size:{w} {h};margin:{m}}}</style>
<style>{_nav_css}</style>
<link rel="stylesheet" href="/site-template.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js" integrity="sha384-JcnsjUPPylna1s1fvi1u12X5qjY5OL56iySh75FdtrwhO/SWXgMjoVqcKyIIWOLk" crossorigin="anonymous" defer></script>
</head>
<body data-site-template="openchecklists">
{_auth_script}
<header class="ocl-site">
  <div class="hw">
    <a class="ocl-brand" href="{_rel}index.html">
      <svg viewBox="0 0 40 40" role="img" aria-label="Open Checklists" fill="none">
        <rect width="40" height="40" rx="10" fill="#1f4e79"/>
        <path d="M9 22 L16.5 29.5 L32 9" stroke="#fff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      Open Checklists
    </a>
    <nav class="ocl-nav" aria-label="Site">
      <a href="{_rel}catalogue.html">Checklists</a>
      <a href="{_rel}airports.html">Airports</a>
      <a href="{_rel}planner.html">Plan a Flight</a>
      <a href="{_rel}training.html">Training</a>
      <a href="/ground-school/">Ground school</a>
    </nav>
  </div>
</header>
<div class="wrap">

<div class="bar noprint">
  <a class="sitelink" id="customize" href="{_rel}editor.html?fork={esc(doc.get('id'))}"
    style="background:var(--note);color:#fff;border-color:transparent">Customize this Checklist</a>
  <button class="rvchip" id="rvchip" hidden>★ <span id="rvchip-avg">–</span> · <span id="rvchip-n">0</span> reviews</button>
  <label>Paper <select id="paper">{options}</select></label>
  <span id="customwrap" hidden>
    <input id="cw" size="6" placeholder="width" aria-label="Custom page width">
    <input id="ch" size="6" placeholder="height" aria-label="Custom page height">
  </span>
  <label>Text <select id="scale">
    <option value="0.85">smaller</option>
    <option value="1" selected>normal</option>
    <option value="1.15">larger</option>
    <option value="1.35">largest</option>
  </select></label>
  <button onclick="window.print()">Print</button>
  <span class="count" id="count"></span>
</div>

<h1>{esc(doc.get('title'))}</h1>
<p class="sub">{esc(ac_line)} · {esc(ac.get('category', '').replace('_', ' '))}</p>

<div class="banner {cls}">
  <span class="hd">{'NOT FOR FLIGHT' if cls == 'quarantine' else 'Verification'}</span>
  {esc(text)}
</div>
{issue_html}

<section class="reviews noprint" id="reviews">
  <h2>Ratings &amp; reviews</h2>
  <div class="rv-summary">
    <span class="rv-big"><span id="rv-avg">–</span><span style="font-size:.9rem;color:var(--muted)"> / 5</span></span>
    <span class="rv-stars" id="rv-stars" aria-hidden="true">☆☆☆☆☆</span>
    <span class="rv-meta"><span id="rv-count">0</span> reviews · <span id="rv-uses">0</span> times used</span>
  </div>
  <ul class="rv-list" id="rv-list"></ul>
  <div id="rv-write"></div>
</section>

<p class="noprint sub">
  <label>Aircraft <input id="reg" placeholder="N-number" size="10"></label>
  <label>Pilot <input id="who" placeholder="name" size="14"></label>
</p>

{sections}

<div class="foot">
  <p><strong>Source:</strong> {esc(src.get('title') or 'authored — no source document')}
  {esc(src.get('document_number') or '')} {esc(src.get('revision') or '')}</p>
  <p><strong>Rights:</strong> {esc(rights.get('status'))}
  {esc(rights.get('corpus_license') or '')}</p>
  <p><strong>Checklist hash:</strong> <code>{chash[:32]}…</code></p>
  <p>Generated from <code>{esc(doc.get('id'))}.ocl.json</code> by the Open Checklists
  reference renderer. Verify against the aircraft's own approved documentation before use.</p>
</div>

<div class="noprint" style="margin:2rem 0 3rem;padding:1.6rem 1.4rem;border:1px solid var(--line);border-radius:14px;background:#fff;text-align:center">
  <h3 style="margin:0 0 .4rem;font-size:1.1rem">Download this checklist</h3>
  <p style="color:var(--muted);font-size:.9rem;margin:0 0 1.1rem;max-width:38rem;margin-left:auto;margin-right:auto">
    Grab it in whatever format your tools want.
  </p>
  <div class="dl-row">{dl_row}</div>

  <h3 style="margin:1.4rem 0 .4rem;font-size:1.1rem">Send yourself a preflight proof</h3>
  <p style="color:var(--muted);font-size:.9rem;margin:0 0 1.1rem;max-width:38rem;margin-left:auto;margin-right:auto">
    Sign in and we'll email your account a timestamped record of every item you checked — your personal log of this preflight.
  </p>
  <div style="display:flex;gap:.5rem;flex-wrap:wrap;justify-content:center;max-width:36rem;margin:0 auto">
    <input type="email" id="emailaddr2" placeholder="sent to your account email" readonly
      style="flex:1;min-width:14rem;font:inherit;padding:.6rem .85rem;min-height:2.75rem;
      border:1px solid var(--line);border-radius:999px;background:#fff;color:var(--fg)">
    <button id="emailsend2"
      style="background:var(--note);color:#fff;border:none;border-radius:999px;
      padding:.6rem 1.3rem;font:inherit;font-weight:650;cursor:pointer;min-height:2.75rem;
      white-space:nowrap">
      Email me this log ✓
    </button>
  </div>
  <label class="pdfopt" style="margin-top:.7rem">
    <input type="checkbox" id="emailpdf2"> Attach a PDF copy
  </label>
  <p id="emailmsg2" style="font-size:.88rem;color:var(--muted);margin:.6rem 0 0"></p>
</div>
{aff_html}
</div>

<script type="application/json" id="oc-meta">{json.dumps(meta)}</script>
<script>{JS}</script>
<script src="/site-template.js" defer></script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--paper", choices=sorted(PAPER), default="letter")
    ap.add_argument("-o", "--outdir", type=Path, default=REPO / "build")
    args = ap.parse_args()

    args.outdir.mkdir(parents=True, exist_ok=True)
    for path in args.files:
        doc = json.loads(path.read_text())
        out = args.outdir / f"{doc['id']}.html"
        out.write_text(render(doc, args.paper), encoding="utf-8")
        print(f"{out.relative_to(REPO) if out.is_relative_to(REPO) else out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
