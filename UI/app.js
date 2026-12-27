/* پنل مدیریت مشتریان — React (UMD) + htm — بدون نیاز به ابزار build */
"use strict";
const { useState, useEffect, useMemo, useCallback, useRef } = React;
const html = htm.bind(React.createElement);
const APP_ICON = "/favicon.svg?v=20261219-1";

function AppIcon({ className }) {
  return html`<img className=${className} src=${APP_ICON} alt="" aria-hidden="true" />`;
}

/* ---------------- ابزارهای عمومی ---------------- */
const TOKEN_KEY = "cm_token";
const api = async (path, opts = {}) => {
  const res = await fetch("/api" + path, {
    method: opts.method || "GET",
    headers: {
      "Content-Type": "application/json",
      "X-Session": localStorage.getItem(TOKEN_KEY) || "",
    },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const error = new Error(data.detail || (res.status === 401 ? "برای ادامه وارد شوید." : "خطای نامشخص"));
    error.status = res.status;
    throw error;
  }
  return data;
};

const STATUS_LABEL = {
  pending: "در انتظار", approved: "تأیید شده", rejected: "رد شده",
  cancelled: "لغو شده", stale: "نیاز به ثبت مجدد",
};
const TYPE_LABEL = {
  register: "عضویت فروشنده", edit: "اصلاح مشتری", new_customer: "مشتری جدید",
};
const SELLER_STATUS = {
  pending: "در انتظار تأیید", approved: "فعال", blocked: "مسدود",
};
const FIELD_LABEL = { name: "نام", phone: "تلفن", address: "آدرس" };
const PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹";
const faDigits = (value) => String(value ?? "").replace(/[0-9]/g, (d) => PERSIAN_DIGITS[Number(d)]);
function formatJalaliDateTime(value) {
  if (!value) return "—";
  const text = String(value).trim();
  const parts = text.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?$/);
  if (!parts) return faDigits(text);
  const date = new Date(Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]),
    Number(parts[4] || 0), Number(parts[5] || 0), Number(parts[6] || 0));
  if (Number.isNaN(date.getTime())) return faDigits(text);
  const locale = "fa-IR-u-ca-persian-nu-arabext";
  const jalaliDate = new Intl.DateTimeFormat(locale,
    { year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
  if (!parts[4]) return jalaliDate;
  const timeOptions = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
  if (parts[6]) timeOptions.second = "2-digit";
  const clock = new Intl.DateTimeFormat("fa-IR-u-nu-arabext", timeOptions).format(date);
  return jalaliDate + "، " + clock;
}

function useToast() {
  const [toast, setToast] = useState(null);
  const show = useCallback((msg, err) => {
    setToast({ msg, err });
    setTimeout(() => setToast(null), 4000);
  }, []);
  const node = toast
    ? html`<div className=${"toast " + (toast.err ? "err" : "")} role=${toast.err ? "alert" : "status"} aria-live=${toast.err ? "assertive" : "polite"}>${toast.msg}</div>`
    : null;
  return { show, node };
}

function useFetch(path, deps, onErr) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const reload = useCallback(() => {
    setLoading(true); setError(null);
    return api(path).then((d) => { setData(d); setLoading(false); return d; })
      .catch((e) => { setError(e); if (onErr) onErr(e.message); setLoading(false); });
  }, [path]);
  useEffect(() => { reload(); }, deps || [reload]);
  return [data, loading, reload, error];
}
function useDebounced(value, delay = 300) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => { const timer = setTimeout(() => setDebounced(value), delay); return () => clearTimeout(timer); }, [value, delay]);
  return debounced;
}
function Pager({ data, onPage, loading }) {
  if (!data || typeof data.total !== "number") return null;
  const limit = Number(data.limit) || 50, offset = Number(data.offset) || 0, total = data.total;
  const start = total ? offset + 1 : 0, end = Math.min(offset + limit, total);
  return html`<div className="pager" aria-label="صفحه‌بندی">
    <span>نمایش ${faDigits(start)} تا ${faDigits(end)} از ${faDigits(total)} مورد</span>
    <button className="btn ghost sm" disabled=${loading || offset <= 0} onClick=${() => onPage(Math.max(0, offset-limit))}>قبلی</button>
    <span>صفحه ${faDigits(Math.floor(offset/limit)+1)} از ${faDigits(Math.max(1,Math.ceil(total/limit)))}</span>
    <button className="btn ghost sm" disabled=${loading || offset+limit >= total} onClick=${() => onPage(offset+limit)}>بعدی</button>
  </div>`;
}
const FetchState = ({ loading, error, retry }) => error
  ? html`<div className="error-box" role="alert">بارگذاری انجام نشد: ${error.message} <button className="btn ghost sm" onClick=${retry}>تلاش دوباره</button></div>`
  : loading ? html`<div className="note" role="status">در حال بارگذاری…</div>` : null;


/* ---------------- اجزای مشترک ---------------- */
const Chip = ({ type, text }) =>
  html`<span className=${"chip " + type}>${text}</span>`;

const Empty = ({ text }) => html`<div className="note">${text}</div>`;

function ExcelActionIcon({ upload = false }) {
  return html`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6" />
    <path d=${upload ? "M12 17v-6m-3 3 3-3 3 3" : "M12 11v6m-3-3 3 3 3-3"} />
  </svg>`;
}

function KnowledgeExcelTools({ kind, toast, onDone }) {
  const labels = { sellers: "فروشندگان", routes: "مسیرها", customers: "مشتریان" };
  const inputRef = React.useRef(null);
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const close = () => {
    if (busy) return;
    setFile(null);
    setOpen(false);
  };
  const upload = async () => {
    if (!file || busy) return;
    setBusy(true);
    try {
      const res = await fetch("/api/knowledge-excel/" + kind + "/import", {
        method: "POST",
        headers: {
          "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          "X-Session": localStorage.getItem(TOKEN_KEY) || "",
        },
        body: await file.arrayBuffer(),
      });
      const result = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(result.detail || "بارگذاری فایل ناموفق بود.");
      toast(faDigits(result.rows) + " ردیف با موفقیت ثبت شد." + (result.backup ? " نسخه پشتیبان مشتریان تهیه شد." : ""));
      setFile(null);
      setOpen(false);
      if (onDone) onDone();
    } catch (e) { toast(e.message, true); }
    finally { setBusy(false); }
  };
  return html`<div className="excel-tools" role="group" aria-label=${"ابزارهای اکسل؛ " + labels[kind]}>
    <button type="button" className="btn excel-action excel-action-import" onClick=${() => setOpen(true)}>
      <${ExcelActionIcon} upload=${true} /> ثبت با فایل اکسل
    </button>
    <a className="btn excel-action excel-action-export" href=${"/api/knowledge-excel/" + kind + "/export"} download>
      <${ExcelActionIcon} /> خروجی اکسل
    </a>
    ${open && html`
      <${Modal} variant="excel-import" title=${"ثبت با فایل اکسل — " + labels[kind]} onClose=${close} closeDisabled=${busy}>
        <div className="excel-import-body">
          <div className="excel-import-step">
            <span className="excel-import-number" aria-hidden="true">۱</span>
            <div>
              <strong>دریافت فایل نمونه</strong>
              <p>فایل نمونه را دانلود کنید و ردیف‌های خود را زیر سرستون‌ها وارد کنید.</p>
              <a className="btn ghost sm" href=${"/api/knowledge-excel/" + kind + "/template"} download>دانلود فایل اکسل نمونه</a>
            </div>
          </div>
          <div className="excel-import-step">
            <span className="excel-import-number" aria-hidden="true">۲</span>
            <div>
              <strong>بارگذاری فایل تکمیل‌شده</strong>
              <p>فایل با پسوند ‎.xlsx را انتخاب کنید و سپس روی «بارگذاری و ثبت» بزنید.</p>
              <div className="excel-import-file">
                <span>فایل</span>
                <bdi title=${file?.name} aria-live="polite">${file?.name || "فایل انتخاب نشده"}</bdi>
                <button type="button" className="btn sm" disabled=${busy} onClick=${() => inputRef.current?.click()}>انتخاب فایل اکسل…</button>
                <input ref=${inputRef} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                  hidden onChange=${(event) => setFile(event.target.files[0] || null)} />
              </div>
            </div>
          </div>
          <div className="foot">
            <button type="button" className="btn green" disabled=${!file || busy} onClick=${upload}>${busy ? "در حال ثبت…" : "بارگذاری و ثبت"}</button>
            <button type="button" className="btn ghost" disabled=${busy} onClick=${close}>انصراف</button>
          </div>
        </div>
      <//>`}
  </div>`;
}

function Modal({ title, onClose, children, variant, closeDisabled }) {
  const ref = React.useRef(null), previous = React.useRef(null);
  const closeRef = React.useRef(onClose);
  closeRef.current = onClose;
  const titleId = React.useMemo(() => "dialog-" + Math.random().toString(36).slice(2), []);
  useEffect(() => {
    previous.current = document.activeElement;
    const root = ref.current;
    const focusable = () => root ? [...root.querySelectorAll(
      'button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),a[href],[tabindex]:not([tabindex="-1"])'
    )].filter((el) => !el.hidden && !el.closest('[hidden],[inert],[aria-hidden="true"]') && el.getClientRects().length) : [];
    const focusFirst = () => { const els = focusable(); (els[0] || root)?.focus(); };
    focusFirst();
    const key = (e) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        e.preventDefault(); e.stopPropagation(); closeRef.current(); return;
      }
      if (e.key !== "Tab") return;
      const els = focusable();
      if (!els.length) { e.preventDefault(); root?.focus(); return; }
      if (!root.contains(document.activeElement)) {
        e.preventDefault(); (e.shiftKey ? els[els.length - 1] : els[0]).focus(); return;
      }
      if (e.shiftKey && document.activeElement === els[0]) {
        e.preventDefault(); els[els.length - 1].focus();
      } else if (!e.shiftKey && document.activeElement === els[els.length - 1]) {
        e.preventDefault(); els[0].focus();
      }
    };
    const keepFocusInside = (e) => {
      if (root && !root.contains(e.target)) focusFirst();
    };
    document.addEventListener("keydown", key);
    document.addEventListener("focusin", keepFocusInside);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("focusin", keepFocusInside);
      if (previous.current?.isConnected && typeof previous.current.focus === "function") previous.current.focus();
    };
  }, []);
  return html`<div className="modal-back" onClick=${(e) => { if(e.target===e.currentTarget) onClose(); }}>
    <div className=${variant ? "modal " + variant : "modal"} role="dialog" aria-modal="true" aria-labelledby=${titleId} tabIndex="-1" ref=${ref}>
      ${variant === "excel-import" ? html`<div className="excel-import-head"><h3 id=${titleId}>${title}</h3>
        <button type="button" className="btn ghost sm" aria-label="بستن" disabled=${closeDisabled} onClick=${onClose}>×</button></div>`
        : html`<h3 id=${titleId}>${title}</h3>`}
      ${children}
    </div>
  </div>`;
}

/* ---------------- ورود ---------------- */
function Login({ onLogin }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const res = await api("/login", { method: "POST", body: { username, password } });
      localStorage.setItem(TOKEN_KEY, res.token);
      onLogin(res);
    } catch (exc) {
      setErr(exc.message);
    } finally { setBusy(false); }
  };

  return html`<div className="login-wrap">
    <form className="login-card" onSubmit=${submit}>
      <${AppIcon} className="login-mark" />
      <h1>پنل مدیریت مشتریان</h1>
      <p>ورود مدیران — ربات بله به‌روزرسانی فروشندگان</p>
      ${err && html`<div className="login-err">${err}</div>`}
      <div className="field">
        <label>نام کاربری</label>
        <input value=${username} onChange=${(e) => setUsername(e.target.value)}
               autoFocus autoComplete="username" />
      </div>
      <div className="field">
        <label>گذرواژه</label>
        <input type="password" value=${password}
               onChange=${(e) => setPassword(e.target.value)}
               autoComplete="current-password" />
      </div>
      <button className="btn" disabled=${busy}>${busy ? "در حال ورود..." : "ورود"}</button>
    </form>
  </div>`;
}

/* ---------------- داشبورد ---------------- */
function Dashboard({ toast }) {
  const [data, loading, reload, error] = useFetch("/stats", [], (m) => toast(m, true));
  if (loading || error || !data) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;
  const s = data.stats;
  const card = (num, lbl, warn) =>
    html`<div className=${"stat" + (warn ? " warn" : "")}>
      <div className="num">${faDigits(num)}</div><div className="lbl">${lbl}</div></div>`;
  return html`
    <section className="dashboard-banner" aria-label="معرفی داشبورد">
      <div className="banner-copy">
        <span className="banner-kicker">پنل مدیریت مشتریان</span>
        <h2>نمای کلی سامانه</h2>
        <p>وضعیت درخواست‌ها، مشتریان و فعالیت‌های اخیر را یک‌جا دنبال کنید.</p>
      </div>
      <div className="banner-status"><span className="banner-pulse"></span>داشبورد مدیریتی</div>
      <span className="banner-orb orb-one" aria-hidden="true"></span>
      <span className="banner-orb orb-two" aria-hidden="true"></span>
    </section>
    <div className="grid">
      ${card(s.requests_pending, "درخواست در انتظار تأیید", s.requests_pending > 0)}
      ${card(s.customers, "مشتری فعال")}
      ${card(s.sellers, "فروشنده فعال")}
      ${card(s.sellers_pending, "فروشنده در انتظار تأیید", s.sellers_pending > 0)}
      ${card(s.routes, "مسیر فعال")}
      ${card(s.admins, "مدیر فعال")}
      ${card(s.requests_approved, "درخواست تأییدشده")}
      ${card(s.requests_rejected, "درخواست ردشده")}
    </div>
    <div className="card">
      <h2>آخرین رویدادها</h2>
      <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table><tbody>
        ${data.recent_history.map((h) => html`<tr key=${h.id}>
          <td className="note">${formatJalaliDateTime(h.ts)}</td>
          <td><b>${h.actor}</b></td>
          <td>${h.action}</td>
          <td>${h.entity}</td>
          <td className="note">${h.details}</td>
        </tr>`)}
      </tbody></table></div>
      <div className="row" style=${{ marginTop: "10px" }}>
        <button className="btn ghost sm" onClick=${reload}>به‌روزرسانی</button>
      </div>
    </div>
    `;
}

/* ---------------- درخواست‌ها (در انتظار + آرشیو) ---------------- */
function RequestsPage({ mode, toast }) {
  const [q, setQ] = useState(""); const dq = useDebounced(q);
  const [type, setType] = useState(""); const [offset, setOffset] = useState(0); const limit = 50;
  const [data, loading, reload, error] = useFetch(
    "/requests?status=" + mode + "&q=" + encodeURIComponent(dq) +
    "&req_type=" + type + "&limit=" + limit + "&offset=" + offset, [mode, dq, type, offset], (m) => toast(m, true));
  const changeFilter = (setter, value) => { setter(value); setOffset(0); };
  const [rejecting, setRejecting] = useState(null);
  const [reason, setReason] = useState("");
  const [assignFor, setAssignFor] = useState(null);
  const [admins, setAdmins] = useState([]);

  const openAssign = async (req) => {
    try {
      const res = await api("/admins");
      setAdmins(res.items);
      setAssignFor(req.id);
    } catch (e) { toast(e.message, true); }
  };

  const decide = async (req, approve, why) => {
    try {
      const res = await api("/requests/" + req.id + "/decide", {
        method: "POST", body: { approve, reason: why || "" },
      });
      toast(approve
        ? "درخواست " + faDigits(req.id) + " تأیید شد." + (res.backup ? " (پشتیبان تهیه شد)" : "")
        : "درخواست " + faDigits(req.id) + " رد شد.");
      setRejecting(null); setReason("");
      reload();
    } catch (e) { toast(e.message, true); reload(); }
  };

  const doAssign = async (id, username) => {
    try {
      await api("/requests/" + id + "/assign", {
        method: "POST", body: { admin_username: username },
      });
      toast("واگذاری انجام شد.");
      setAssignFor(null); reload();
    } catch (e) { toast(e.message, true); }
  };

  const doCancel = async (req) => {
    if (!confirm("درخواست " + faDigits(req.id) + " لغو شود؟")) return;
    try {
      await api("/requests/" + req.id + "/cancel", { method: "POST", body: {} });
      toast("درخواست لغو شد."); reload();
    } catch (e) { toast(e.message, true); }
  };

  const describe = (r) => {
    if (r.req_type === "edit")
      return html`<span>
        مشتری <b>${r.customer_code}</b> — ${FIELD_LABEL[r.field] || r.field}:
        <span className="diff-old">${r.old_value}</span>
        ← <span className="diff-new">${r.new_value}</span>
      </span>`;
    if (r.req_type === "new_customer") {
      let d = {}; try { d = JSON.parse(r.payload || "{}"); } catch (e) {}
      return html`<span>${d.name} (کد ${faDigits(d.code)}) — ${faDigits(d.phone)} — مسیر ${faDigits(d.route_code)}</span>`;
    }
    return html`<span>عضویت فروشنده جدید</span>`;
  };

  const items = (data && data.items) || [];
  return html`
    <div className="toolbar">
      <input aria-label="جستجوی درخواست‌ها" placeholder="جستجو (کد فروشنده، کد مشتری، مقدار...)"
             value=${q} onChange=${(e) => changeFilter(setQ, e.target.value)} />
      <select value=${type} onChange=${(e) => changeFilter(setType, e.target.value)}>
        <option value="">همه انواع</option>
        <option value="edit">اصلاح</option>
        <option value="new_customer">مشتری جدید</option>
        <option value="register">عضویت</option>
      </select>
    </div>
    ${mode === "pending" && data && !loading && !error && items.length === 0 &&
      html`<div className="ok-box">درخواستی در انتظار تأیید نیست.</div>`}
    <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table>
      <thead><tr>
        <th>شناسه</th><th>نوع</th><th>فروشنده</th><th>شرح درخواست</th>
        <th>تاریخ ثبت</th>
        ${mode === "pending"
          ? html`<th>مسئول</th><th>عملیات</th>`
          : html`<th>وضعیت</th><th>تصمیم‌گیرنده</th><th>علت رد</th>`}
      </tr></thead>
      <tbody>
        ${items.map((r) => html`<tr key=${r.id}>
          <td><b>${faDigits(r.id)}</b></td>
          <td>${TYPE_LABEL[r.req_type]}</td>
          <td>${faDigits(r.seller_code)}${r.seller_name ? " (" + r.seller_name + ")" : ""}</td>
          <td style=${{ whiteSpace: "normal" }}>${describe(r)}</td>
          <td className="note">${formatJalaliDateTime(r.created_at)}</td>
          ${mode === "pending" ? html`<td>${r.assigned_admin_name || "—"}</td>
            <td className="actions-cell">
              <div className="actions-group">
                <button className="action-btn approve" onClick=${() => { if (confirm("درخواست " + faDigits(r.id) + " تأیید شود؟")) decide(r, true); }}><span aria-hidden="true">✓</span> تأیید</button>
                <button className="action-btn reject" onClick=${() => { setRejecting(r); setReason(""); }}><span aria-hidden="true">×</span> رد</button>
                <button className="action-btn assign" onClick=${() => openAssign(r)}><span aria-hidden="true">↗</span> واگذاری</button>
                <button className="action-btn cancel" onClick=${() => doCancel(r)}><span aria-hidden="true">−</span> لغو</button>
              </div>
            </td>`
          : html`<td><${Chip} type=${r.status} text=${STATUS_LABEL[r.status]} /></td>
            <td>${r.decided_by_name || "—"}</td>
            <td className="note" style=${{ whiteSpace: "normal" }}>${r.reject_reason || "—"}</td>`}
        </tr>`)}
      </tbody>
    </table></div>
    <${FetchState} loading=${loading} error=${error} retry=${reload} />
    <${Pager} data=${data} loading=${loading} onPage=${setOffset} />
    ${rejecting && html`<${Modal} title=${"رد درخواست " + faDigits(rejecting.id)}
        onClose=${() => setRejecting(null)}>
      <p className="note">ثبت علت رد الزامی است و برای فروشنده ارسال می‌شود.</p>
      <textarea value=${reason} onChange=${(e) => setReason(e.target.value)}
                placeholder="مثلاً: شماره تلفن با مدارک مطابقت ندارد"></textarea>
      <div className="foot">
        <button className="btn red" disabled=${!reason.trim()}
                onClick=${() => decide(rejecting, false, reason)}>ثبت رد</button>
        <button className="btn ghost" onClick=${() => setRejecting(null)}>انصراف</button>
      </div>
    <//>`}
    ${assignFor && html`<${Modal} title=${"واگذاری درخواست " + assignFor}
        onClose=${() => setAssignFor(null)}>
      <div className="row">
        ${admins.map((a) => html`<button key=${a.id} className="btn ghost"
          onClick=${() => doAssign(assignFor, a.username)}>${a.display_name}</button>`)}
      </div>
    <//>`}
  `;
}

/* ---------------- فروشندگان ---------------- */
function SellersPage({ me, toast }) {
  const [data, loading, reload, error] = useFetch("/sellers", [], (m) => toast(m, true));
  const [routesData] = useFetch("/routes", []);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ code: "", display_name: "", status: "approved" });
  const [editing, setEditing] = useState(null);
  const [routesFor, setRoutesFor] = useState(null);
  const [picked, setPicked] = useState([]);

  const add = async () => {
    try {
      await api("/sellers", { method: "POST", body: form });
      toast("فروشنده اضافه شد."); setAdding(false);
      setForm({ code: "", display_name: "", status: "approved" });
      reload();
    } catch (e) { toast(e.message, true); }
  };

  const save = async () => {
    try {
      await api("/sellers/" + editing.id, { method: "PATCH", body: editing });
      toast("ذخیره شد."); setEditing(null); reload();
    } catch (e) { toast(e.message, true); }
  };

  const remove = async (s) => {
    if (!confirm("فروشنده «" + (s.display_name || faDigits(s.code)) + "» حذف شود؟ اگر مشتری یا درخواست باز داشته باشد، حذف انجام نمی‌شود.")) return;
    try {
      await api("/sellers/" + s.id, { method: "DELETE" });
      toast("فروشنده حذف شد."); reload();
    } catch (e) { toast(e.message, true); }
  };

  const openRoutes = (s) => {
    setRoutesFor(s);
    setPicked(s.routes || []);
  };

  const saveRoutes = async () => {
    try {
      await api("/sellers/" + routesFor.id + "/routes", {
        method: "POST", body: { routes: picked },
      });
      toast("تخصیص مسیرها ذخیره شد."); setRoutesFor(null); reload();
    } catch (e) { toast(e.message, true); }
  };

  const routes = (routesData && routesData.items) || [];
  const items = (data && data.items) || [];
  if (loading || error || !data) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;
  return html`
    <div className="toolbar">
      <button className="btn" onClick=${() => setAdding(true)}>+ افزودن فروشنده</button>
      <${KnowledgeExcelTools} kind="sellers" toast=${toast} onDone=${reload} />
    </div>
    <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table>
      <thead><tr><th>کد</th><th>نام</th><th>وضعیت</th><th>مسیرها</th><th>عملیات</th></tr></thead>
      <tbody>
        ${items.map((s) => html`<tr key=${s.id}>
          <td><b>${faDigits(s.code)}</b></td>
          <td>${s.display_name || "—"}</td>
          <td><${Chip} type=${s.status === "approved" ? "approved" : s.status}
                 text=${SELLER_STATUS[s.status] || s.status} /></td>
          <td>${faDigits((s.routes || []).join("، ")) || "—"}</td>
          <td className="actions-cell">
            <div className="actions-group">
              <button className="action-btn edit" onClick=${() => setEditing({ ...s })}><span aria-hidden="true">✎</span> ویرایش</button>
              <button className="action-btn assign" onClick=${() => openRoutes(s)}><span aria-hidden="true">⌁</span> مسیرها</button>
              ${me && me.role === "senior" && html`<button className="action-btn reject" onClick=${() => remove(s)}><span aria-hidden="true">×</span> حذف</button>`}
            </div>
          </td>
        </tr>`)}
      </tbody>
    </table></div>
    ${adding && html`<${Modal} title="افزودن فروشنده" onClose=${() => setAdding(false)}>
      <div className="form-grid">
        <div className="field"><label>کد فروشنده (عدد)</label>
          <input value=${form.code}
                 onChange=${(e) => setForm({ ...form, code: e.target.value })} /></div>
        <div className="field"><label>نام نمایشی</label>
          <input value=${form.display_name}
                 onChange=${(e) => setForm({ ...form, display_name: e.target.value })} /></div>
        <div className="field"><label>وضعیت اولیه</label>
          <select value=${form.status}
                  onChange=${(e) => setForm({ ...form, status: e.target.value })}>
            <option value="approved">فعال</option>
            <option value="pending">در انتظار تأیید</option>
          </select></div>
      </div>
      <div className="foot">
        <button className="btn" onClick=${add}>ثبت</button>
        <button className="btn ghost" onClick=${() => setAdding(false)}>انصراف</button>
      </div>
    <//>`}
    ${editing && html`<${Modal} title=${"ویرایش فروشنده " + faDigits(editing.code)}
        onClose=${() => setEditing(null)}>
      <div className="form-grid">
        <div className="field"><label>نام نمایشی</label>
          <input value=${editing.display_name}
                 onChange=${(e) => setEditing({ ...editing, display_name: e.target.value })} /></div>
        <div className="field"><label>وضعیت</label>
          <select value=${editing.status}
                  onChange=${(e) => setEditing({ ...editing, status: e.target.value })}>
            <option value="approved">فعال</option>
            <option value="pending">در انتظار تأیید</option>
            <option value="blocked">مسدود</option>
          </select></div>
      </div>
      <div className="foot">
        <button className="btn" onClick=${save}>ذخیره</button>
        <button className="btn ghost" onClick=${() => setEditing(null)}>انصراف</button>
      </div>
    <//>`}
    ${routesFor && html`<${Modal}
        title=${"مسیرهای مجاز فروشنده " + faDigits(routesFor.code) + " (چند مسیر قابل انتخاب است)"}
        onClose=${() => setRoutesFor(null)}>
      <div className="checkbox-row">
        ${routes.map((r) => html`<label key=${r.code}
          className=${picked.includes(r.code) ? "on" : ""}>
          <input type="checkbox" checked=${picked.includes(r.code)}
            onChange=${(e) => setPicked(e.target.checked
              ? [...picked, r.code] : picked.filter((c) => c !== r.code))} />
          ${faDigits(r.code)} ${r.name ? "— " + r.name : ""}
        </label>`)}
      </div>
      <div className="foot">
        <button className="btn" onClick=${saveRoutes}>ذخیره تخصیص‌ها</button>
        <button className="btn ghost" onClick=${() => setRoutesFor(null)}>انصراف</button>
      </div>
    <//>`}
  `;
}

/* ---------------- مسیرها ---------------- */
function RoutesPage({ me, toast }) {
  const [data, loading, reload, error] = useFetch("/routes", [], (m) => toast(m, true));
  const [form, setForm] = useState({ code: "", name: "" });
  const [editing, setEditing] = useState(null);

  const add = async () => {
    try {
      await api("/routes", { method: "POST", body: form });
      toast("مسیر اضافه شد."); setForm({ code: "", name: "" }); reload();
    } catch (e) { toast(e.message, true); }
  };
  const toggle = async (r) => {
    if (r.active && !confirm("مسیر " + faDigits(r.code) + " غیرفعال شود؟")) return;
    try {
      await api("/routes/" + r.id, { method: "PATCH", body: { active: !r.active } });
      reload();
    } catch (e) { toast(e.message, true); }
  };

  const save = async () => {
    try {
      await api("/routes/" + editing.id, { method: "PATCH", body: editing });
      toast("مسیر به‌روزرسانی شد."); setEditing(null); reload();
    } catch (e) { toast(e.message, true); }
  };

  const remove = async (r) => {
    if (!confirm("مسیر «" + faDigits(r.code) + (r.name ? " — " + r.name : "") + "» حذف شود؟ اگر مشتری داشته باشد، حذف انجام نمی‌شود.")) return;
    try {
      await api("/routes/" + r.id, { method: "DELETE" });
      toast("مسیر حذف شد."); reload();
    } catch (e) { toast(e.message, true); }
  };

  const items = (data && data.items) || [];
  if (loading || error || !data) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;
  return html`
    <div className="card">
      <h2>افزودن مسیر جدید</h2>
      <div className="form-grid">
        <div className="field"><label>کد مسیر</label>
          <input value=${form.code}
                 onChange=${(e) => setForm({ ...form, code: e.target.value })} /></div>
        <div className="field"><label>نام مسیر</label>
          <input value=${form.name}
                 onChange=${(e) => setForm({ ...form, name: e.target.value })} /></div>
        <div className="field" style=${{ alignSelf: "end" }}>
          <div className="row">
            <button className="btn" onClick=${add}>افزودن</button>
            <${KnowledgeExcelTools} kind="routes" toast=${toast} onDone=${reload} />
          </div>
        </div>
      </div>
    </div>
    <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table>
      <thead><tr><th>کد</th><th>نام</th><th>وضعیت</th><th>تعداد مشتری</th>
        <th>فروشندگان مجاز</th><th>عملیات</th></tr></thead>
      <tbody>
        ${items.map((r) => html`<tr key=${r.id}>
          <td><b>${faDigits(r.code)}</b></td>
          <td>${r.name || "—"}</td>
          <td><${Chip} type=${r.active ? "on" : "off"}
                 text=${r.active ? "فعال" : "غیرفعال"} /></td>
          <td>${faDigits(r.customers)}</td>
          <td>${faDigits((r.sellers || []).join("، ")) || "—"}</td>
          <td className="actions-cell"><div className="actions-group">
            <button className="action-btn edit" onClick=${() => setEditing({ ...r })}><span aria-hidden="true">✎</span> ویرایش</button>
            <button className=${"action-btn " + (r.active ? "cancel" : "approve")} onClick=${() => toggle(r)}>
              <span aria-hidden="true">${r.active ? "◌" : "✓"}</span>
              ${r.active ? "غیرفعال‌سازی" : "فعال‌سازی"}</button>
            ${me && me.role === "senior" && html`<button className="action-btn reject" onClick=${() => remove(r)}><span aria-hidden="true">×</span> حذف</button>`}
          </div></td>
        </tr>`)}
      </tbody>
    </table></div>
    ${editing && html`<${Modal} title=${"ویرایش مسیر " + faDigits(editing.code)} onClose=${() => setEditing(null)}>
      <div className="form-grid">
        <div className="field"><label>کد مسیر (ثابت)</label><input value=${faDigits(editing.code)} readOnly /></div>
        <div className="field"><label>نام مسیر</label>
          <input value=${editing.name || ""} onChange=${(e) => setEditing({ ...editing, name: e.target.value })} /></div>
        <div className="field"><label>وضعیت</label>
          <select value=${editing.active ? "1" : "0"} onChange=${(e) => setEditing({ ...editing, active: e.target.value === "1" })}>
            <option value="1">فعال</option><option value="0">غیرفعال</option>
          </select></div>
      </div>
      <div className="foot">
        <button className="btn" onClick=${save}>ذخیره</button>
        <button className="btn ghost" onClick=${() => setEditing(null)}>انصراف</button>
      </div>
    <//>`}`;
}

/* ---------------- مدیران ---------------- */
function AdminsPage({ me, toast }) {
  const [data, loading, reload, error] = useFetch("/admins", [], (m) => toast(m, true));
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ username: "", display_name: "", password: "", role: "reviewer" });
  const [editing, setEditing] = useState(null);

  const add = async () => {
    try {
      await api("/admins", { method: "POST", body: form });
      toast("مدیر اضافه شد."); setAdding(false);
      setForm({ username: "", display_name: "", password: "", role: "reviewer" });
      reload();
    } catch (e) { toast(e.message, true); }
  };
  const save = async () => {
    if (editing.active === false && data.items.some((a) => a.id === editing.id && a.active) &&
        !confirm("حساب «" + editing.username + "» غیرفعال شود؟ این مدیر دیگر نمی‌تواند وارد پنل شود.")) return;
    const body = { ...editing };
    if (!body.password) delete body.password;
    try {
      await api("/admins/" + editing.id, { method: "PATCH", body });
      toast("ذخیره شد."); setEditing(null); reload();
    } catch (e) { toast(e.message, true); }
  };

  const limited = data && data.limited;
  const items = (data && data.items) || [];
  if (loading || error || !data) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;
  return html`
    ${limited && html`<div className="warn-box">
      مدیریت حساب مدیران فقط برای «مدیر ارشد» مجاز است؛ شما فقط فهرست را می‌بینید.
    </div>`}
    ${!limited && html`<div className="toolbar">
      <button className="btn" onClick=${() => setAdding(true)}>+ افزودن مدیر</button>
    </div>`}
    <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table>
      <thead><tr>
        <th>نام کاربری</th><th>نام</th>${!limited && html`<th>حساب بله</th>`}
        <th>نقش</th>${!limited && html`<th>وضعیت</th><th>عملیات</th>`}
      </tr></thead>
      <tbody>
        ${items.map((a) => html`<tr key=${a.id}>
          <td><b>${a.username}</b></td>
          <td>${a.display_name}</td>
          ${!limited && html`<td className="note">${a.bale_chat_id ? faDigits(a.bale_chat_id) : "متصل نیست (فرمان /link در بله)"}</td>`}
          <td><${Chip} type=${a.role}
                 text=${a.role === "senior" ? "مدیر ارشد" : "بررسی‌کننده"} /></td>
          ${!limited && html`<td><${Chip} type=${a.active ? "on" : "off"}
                 text=${a.active ? "فعال" : "غیرفعال"} /></td>
            <td className="actions-cell"><div className="actions-group"><button className="action-btn edit" onClick=${() => setEditing({
              id: a.id, username: a.username, display_name: a.display_name,
              bale_chat_id: a.bale_chat_id || "", role: a.role, active: !!a.active,
              password: "",
            })}><span aria-hidden="true">✎</span> ویرایش</button></div></td>`}
        </tr>`)}
      </tbody>
    </table></div>
    ${adding && html`<${Modal} title="افزودن مدیر" onClose=${() => setAdding(false)}>
      <div className="form-grid">
        <div className="field"><label>نام کاربری</label>
          <input value=${form.username}
                 onChange=${(e) => setForm({ ...form, username: e.target.value })} /></div>
        <div className="field"><label>نام نمایشی</label>
          <input value=${form.display_name}
                 onChange=${(e) => setForm({ ...form, display_name: e.target.value })} /></div>
        <div className="field"><label>گذرواژه (حداقل ۶ نویسه)</label>
          <input type="password" value=${form.password}
                 onChange=${(e) => setForm({ ...form, password: e.target.value })} /></div>
        <div className="field"><label>نقش</label>
          <select value=${form.role}
                  onChange=${(e) => setForm({ ...form, role: e.target.value })}>
            <option value="reviewer">مدیر بررسی‌کننده</option>
            <option value="senior">مدیر ارشد</option>
          </select></div>
      </div>
      <p className="note">مدیر جدید می‌تواند حساب بله خود را با فرمان
        «/link نام‌کاربری گذرواژه» به ربات متصل کند.</p>
      <div className="foot">
        <button className="btn" onClick=${add}>ثبت</button>
        <button className="btn ghost" onClick=${() => setAdding(false)}>انصراف</button>
      </div>
    <//>`}
    ${editing && html`<${Modal} title=${"ویرایش مدیر " + editing.username}
        onClose=${() => setEditing(null)}>
      <div className="form-grid">
        <div className="field"><label>نام نمایشی</label>
          <input value=${editing.display_name}
                 onChange=${(e) => setEditing({ ...editing, display_name: e.target.value })} /></div>
        <div className="field"><label>شناسه گفتگوی بله (اختیاری)</label>
          <input value=${editing.bale_chat_id}
                 onChange=${(e) => setEditing({ ...editing, bale_chat_id: e.target.value })} /></div>
        <div className="field"><label>نقش</label>
          <select value=${editing.role}
                  onChange=${(e) => setEditing({ ...editing, role: e.target.value })}>
            <option value="reviewer">مدیر بررسی‌کننده</option>
            <option value="senior">مدیر ارشد</option>
          </select></div>
        <div className="field"><label>وضعیت</label>
          <select value=${editing.active ? "1" : "0"}
                  onChange=${(e) => setEditing({ ...editing, active: e.target.value === "1" })}>
            <option value="1">فعال</option>
            <option value="0">غیرفعال (مسدود)</option>
          </select></div>
        <div className="field"><label>گذرواژه جدید (خالی = بدون تغییر)</label>
          <input type="password" value=${editing.password}
                 onChange=${(e) => setEditing({ ...editing, password: e.target.value })} /></div>
      </div>
      <div className="foot">
        <button className="btn" onClick=${save}>ذخیره</button>
        <button className="btn ghost" onClick=${() => setEditing(null)}>انصراف</button>
      </div>
    <//>`}
  `;
}

/* ---------------- مشتریان ---------------- */
function CustomersPage({ me, toast }) {
  const [q, setQ] = useState("");
  const [seller, setSeller] = useState("");
  const [route, setRoute] = useState("");
  const dq = useDebounced(q); const [offset, setOffset] = useState(0); const limit = 50;
  const [data, loading, reload, error] = useFetch(
    "/customers?q=" + encodeURIComponent(dq) + "&seller=" + encodeURIComponent(seller) +
    "&route=" + encodeURIComponent(route) + "&limit=" + limit + "&offset=" + offset, [dq, seller, route, offset], (m) => toast(m, true));
  const [sellersData] = useFetch("/sellers", []);
  const [routesData] = useFetch("/routes", []);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState(null);
  const emptyForm = () => ({ code: "", seller_code: "", route_code: "", name: "", phone: "", address: "" });
  const [form, setForm] = useState(emptyForm);

  const items = (data && data.items) || [];
  const sellers = (sellersData && sellersData.items) || [];
  const routes = (routesData && routesData.items) || [];
  const csvExportUrl = "/api/export/csv?q=" + encodeURIComponent(q) +
    "&seller=" + encodeURIComponent(seller) + "&route=" + encodeURIComponent(route);
  const excelExportUrl = "/api/export/xlsx?q=" + encodeURIComponent(q) +
    "&seller=" + encodeURIComponent(seller) + "&route=" + encodeURIComponent(route);
  const openAdd = () => { setForm(emptyForm()); setAdding(true); };
  const openEdit = (c) => {
    setForm({ code: c.code, seller_code: c.seller_code || "", route_code: c.route_code || "",
      name: c.name || "", phone: c.phone || "", address: c.address || "" });
    setEditing(c);
  };
  const add = async () => {
    try {
      await api("/customers", { method: "POST", body: form });
      toast("مشتری اضافه شد و فایل اکسل به‌روزرسانی شد."); setAdding(false); reload();
    } catch (e) { toast(e.message, true); }
  };
  const save = async () => {
    try {
      await api("/customers/" + editing.id, { method: "PATCH", body: form });
      toast("اطلاعات مشتری ذخیره و فایل اکسل به‌روزرسانی شد."); setEditing(null); reload();
    } catch (e) { toast(e.message, true); }
  };
  const remove = async (c) => {
    if (!confirm("مشتری «" + (c.name || faDigits(c.code)) + "» حذف شود؟ پیش از حذف، نسخهٔ پشتیبان اکسل تهیه می‌شود.")) return;
    try {
      await api("/customers/" + c.id, { method: "DELETE" });
      toast("مشتری حذف شد؛ نسخهٔ پشتیبان اکسل نیز ثبت شد."); reload();
    } catch (e) { toast(e.message, true); }
  };
  return html`
    <p className="note export-help">تغییرات مشتری در فایل اکسل منبع نیز ثبت می‌شود و پیش از هر تغییر، پشتیبان تهیه خواهد شد.</p>
    <div className="toolbar">
      <button className="btn" onClick=${openAdd}>+ افزودن مشتری</button>
      <${KnowledgeExcelTools} kind="customers" toast=${toast} onDone=${reload} />
      <input aria-label="جستجوی مشتریان" placeholder="جستجو (کد، نام، تلفن، آدرس)"
             value=${q} onChange=${(e) => { setQ(e.target.value); setOffset(0); }} />
      <select value=${seller} onChange=${(e) => { setSeller(e.target.value); setOffset(0); }}>
        <option value="">همه فروشندگان</option>
        ${((sellersData && sellersData.items) || []).map((s) =>
          html`<option key=${s.code} value=${s.code}>${faDigits(s.code)}</option>`)}
      </select>
      <select value=${route} onChange=${(e) => { setRoute(e.target.value); setOffset(0); }}>
        <option value="">همه مسیرها</option>
        ${((routesData && routesData.items) || []).map((r) =>
          html`<option key=${r.code} value=${r.code}>${faDigits(r.code)} ${r.name}</option>`)}
      </select>
      <a className="btn ghost" href=${csvExportUrl} target="_blank"
         rel="noreferrer">خروجی CSV</a>
      <a className="btn" href=${excelExportUrl} download>خروجی Excel (داده و تغییرات)</a>
      <a className="btn ghost" href="/api/excel/download"
         download>دانلود فایل اکسل اصلی</a>
    </div>
    <p className="note export-help">CSV: خروجی متنی سازگار با صفحه‌گسترده‌ها؛ Excel (داده و تغییرات): خروجی گزارش اکسل با فیلترهای فعلی؛ دانلود فایل اکسل اصلی: دریافت فایل منبع سامانه.</p>
    <${FetchState} loading=${loading} error=${error} retry=${reload} />
    <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table>
      <thead><tr><th>کد مشتری</th><th>نام</th><th>تلفن</th><th>آدرس</th>
        <th>کد مسیر</th><th>کد فروشنده</th><th>عملیات</th></tr></thead>
      <tbody>
        ${items.map((c) => html`<tr key=${c.code}>
          <td><b>${faDigits(c.code)}</b></td><td>${c.name}</td><td>${faDigits(c.phone)}</td>
          <td style=${{ whiteSpace: "normal" }}>${c.address}</td>
          <td>${faDigits(c.route_code)}</td><td>${faDigits(c.seller_code)}</td>
          <td className="actions-cell"><div className="actions-group">
            <button className="action-btn edit" onClick=${() => openEdit(c)}><span aria-hidden="true">✎</span> ویرایش</button>
            ${me && me.role === "senior" && html`<button className="action-btn reject" onClick=${() => remove(c)}><span aria-hidden="true">×</span> حذف</button>`}
          </div></td>
        </tr>`)}
      </tbody>
    </table></div>
    <${Pager} data=${data} loading=${loading} onPage=${setOffset} />
    ${items.length === 0 && !loading && !error && html`<${Empty} text="نتیجه‌ای یافت نشد." />`}
    ${(adding || editing) && html`<${Modal} title=${editing ? "ویرایش مشتری " + faDigits(editing.code) : "افزودن مشتری"}
      onClose=${() => { setAdding(false); setEditing(null); }}>
      <div className="form-grid">
        <div className="field"><label>کد مشتری${editing ? " (ثابت)" : ""}</label>
          <input value=${form.code} readOnly=${!!editing}
            onChange=${(e) => !editing && setForm({ ...form, code: e.target.value })} /></div>
        <div className="field"><label>نام</label>
          <input value=${form.name} onChange=${(e) => setForm({ ...form, name: e.target.value })} /></div>
        <div className="field"><label>تلفن</label>
          <input value=${form.phone} onChange=${(e) => setForm({ ...form, phone: e.target.value })} /></div>
        <div className="field"><label>فروشنده</label>
          <select value=${form.seller_code} onChange=${(e) => setForm({ ...form, seller_code: e.target.value })}>
            <option value="">بدون فروشنده</option>
            ${sellers.map((s) => html`<option key=${s.code} value=${s.code}>${faDigits(s.code)} — ${s.display_name || SELLER_STATUS[s.status] || "فروشنده"}</option>`)}
          </select></div>
        <div className="field"><label>مسیر</label>
          <select value=${form.route_code} onChange=${(e) => setForm({ ...form, route_code: e.target.value })}>
            <option value="">بدون مسیر</option>
            ${routes.map((r) => html`<option key=${r.code} value=${r.code}>${faDigits(r.code)}${r.name ? " — " + r.name : ""}${r.active ? "" : " (غیرفعال)"}</option>`)}
          </select></div>
        <div className="field"><label>آدرس</label>
          <textarea rows="3" value=${form.address} onChange=${(e) => setForm({ ...form, address: e.target.value })} /></div>
      </div>
      <div className="foot">
        <button className="btn" onClick=${editing ? save : add}>${editing ? "ذخیره تغییرات" : "ثبت مشتری"}</button>
        <button className="btn ghost" onClick=${() => { setAdding(false); setEditing(null); }}>انصراف</button>
      </div>
    <//>`}`;
}

/* ---------------- گزارش عملکرد ---------------- */
function ReportsPage({ toast }) {
  const [data, loading, reload, error] = useFetch("/reports", [], (m) => toast(m, true));
  const items = (data && data.items) || [];
  if (loading || error || !data) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;
  return html`
    <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table>
      <thead><tr><th>کد</th><th>نام</th><th>وضعیت</th><th>مسیرها</th>
        <th>مشتریان</th><th>در انتظار</th><th>تأییدشده</th><th>ردشده</th>
        <th>لغوشده</th><th>قدیمی</th></tr></thead>
      <tbody>
        ${items.map((r) => html`<tr key=${r.code}>
          <td><b>${faDigits(r.code)}</b></td>
          <td>${r.display_name || "—"}</td>
          <td><${Chip} type=${r.status === "approved" ? "approved" : r.status}
                 text=${SELLER_STATUS[r.status] || r.status} /></td>
          <td>${faDigits(r.routes || "—")}</td>
          <td>${faDigits(r.customers)}</td>
          <td>${faDigits(r.pending)}</td><td>${faDigits(r.approved)}</td><td>${faDigits(r.rejected)}</td>
          <td>${faDigits(r.cancelled)}</td><td>${faDigits(r.stale)}</td>
        </tr>`)}
      </tbody>
    </table></div>
    ${items.length === 0 && html`<${Empty} text="فروشنده‌ای ثبت نشده است." />`}`;
}

/* ---------------- تاریخچه عملیات ---------------- */
const HISTORY_LABELS = {
  approve: "تأیید", approved: "تأیید", reject: "رد", rejected: "رد", cancel: "لغو",
  cancelled: "لغو", create: "ایجاد", update: "به‌روزرسانی", edit: "ویرایش",
  sync: "همگام‌سازی", login: "ورود", logout: "خروج", message_sent: "ارسال پیام",
  panel: "پنل", bot: "ربات", system: "سامانه", admin: "مدیر",
  "bind-chat": "اتصال حساب", "register-request": "ثبت درخواست عضویت",
  "new-customer-request": "درخواست مشتری جدید", "cancel-request": "لغو درخواست",
  "approve-register": "تأیید عضویت فروشنده", "approve-new-customer": "ثبت مشتری جدید",
  "stale-request": "درخواست نیازمند ثبت مجدد", "request-error": "خطای درخواست",
  "assign-request": "واگذاری درخواست", "sync-excel": "همگام‌سازی اکسل",
  "panel-login": "ورود به پنل", "seed-admin": "ساخت مدیر اولیه",
  "add-seller": "افزودن فروشنده", "update-seller": "ویرایش فروشنده",
  "delete-seller": "حذف فروشنده", "assign-routes": "تخصیص مسیرها",
  "add-route": "افزودن مسیر", "update-route": "ویرایش مسیر",
  "delete-route": "حذف مسیر", "add-admin": "افزودن مدیر",
  "add-customer": "افزودن مشتری", "update-customer": "ویرایش مشتری",
  "delete-customer": "حذف مشتری",
  "update-admin": "ویرایش مدیر", "manual-backup": "تهیه پشتیبان دستی",
  "update-settings": "به‌روزرسانی تنظیمات", "bot-restart": "راه‌اندازی مجدد ربات",
  "app-restart": "اجرای مجدد برنامه", "send-message": "ارسال پیام",
  "link-bale": "اتصال حساب بله",
};
const historyLabel = (value) => HISTORY_LABELS[String(value || "").toLowerCase()] || value || "—";
function HistoryPage({ toast }) {
  const [q, setQ] = useState(""); const dq = useDebounced(q);
  const [offset, setOffset] = useState(0); const limit = 50;
  const [data, loading, reload, error] = useFetch("/history?q=" + encodeURIComponent(dq) + "&limit=" + limit + "&offset=" + offset, [dq, offset],
    (m) => toast(m, true));
  const items = (data && data.items) || [];
  return html`
    <div className="toolbar">
      <input aria-label="جستجو در رویدادها" placeholder="جستجو در رویدادها..."
             value=${q} onChange=${(e) => { setQ(e.target.value); setOffset(0); }} />
    </div>
    <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table>
      <thead><tr><th>زمان</th><th>عامل</th><th>منبع</th><th>عملیات</th>
        <th>موجودیت</th><th>جزئیات</th></tr></thead>
      <tbody>
        ${items.map((h) => html`<tr key=${h.id}>
          <td className="note">${formatJalaliDateTime(h.ts)}</td><td><b>${h.actor}</b></td>
          <td>${historyLabel(h.source)}</td><td>${historyLabel(h.action)}</td>
          <td>${h.entity}</td>
          <td className="note" style=${{ whiteSpace: "normal" }}>${h.details}</td>
        </tr>`)}
      </tbody>
    </table></div>
    <${FetchState} loading=${loading} error=${error} retry=${reload} />
    <${Pager} data=${data} loading=${loading} onPage=${setOffset} />`;
}

/* ---------------- لاگ‌های برنامه ---------------- */
function LogsPage({ toast }) {
  const [data, loading, reload, error] = useFetch("/logs?limit=500", [],
    (m) => toast(m, true));
  if (loading || error || !data) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;
  return html`
    <div className="card">
      <div className="row" style=${{ justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h2>آخرین پیام‌های ثبت‌شده در برنامه</h2>
          <p className="note">حداکثر ۵۰۰ خط پایانی فایل لاگ نمایش داده می‌شود.</p>
        </div>
        <button className="btn ghost" disabled=${loading} onClick=${reload}>
          ${loading ? "در حال بارگذاری..." : "به‌روزرسانی"}
        </button>
      </div>
      ${data && !data.exists && html`<${Empty} text="هنوز فایل لاگ ساخته نشده است." />`}
      ${data && data.exists && data.lines.length === 0 && html`<${Empty} text="لاگی ثبت نشده است." />`}
      ${data && data.lines.length > 0 && html`<pre dir="ltr" style=${{
        maxHeight: "70vh", overflow: "auto", whiteSpace: "pre-wrap",
        wordBreak: "break-word", textAlign: "left", direction: "ltr",
        background: "#0b1220", color: "#e5edf7", padding: "14px",
        borderRadius: "8px", fontSize: "12px", lineHeight: 1.6,
      }}>${data.lines.join("")}</pre>`}
    </div>`;
}

/* ---------------- مدیریت اکسل و پشتیبان‌ها ---------------- */
function ExcelPage({ toast }) {
  const [data, loading, reload, error] = useFetch("/excel/status", [], (m) => toast(m, true));
  const [backups, setBackups] = useState([]);
  const [busy, setBusy] = useState(false);
  const [backupKinds, setBackupKinds] = useState(["customers"]);
  const [backupPath, setBackupPath] = useState("");
  const restoreRef = React.useRef(null);

  useEffect(() => {
    api("/excel/backups").then((r) => setBackups(r.items))
      .catch((e) => toast(e.message, true));
  }, [data]);

  const sync = async () => {
    if (!confirm("محتوای فعلی اکسل با داده‌های فایل همگام شود؟ تغییرات فایل مبنا قرار می‌گیرد.")) return;
    setBusy(true);
    try {
      const r = await api("/excel/sync", { method: "POST", body: {} });
      toast("همگام‌سازی انجام شد: " + faDigits(r.rows) + " ردیف.");
      reload();
    } catch (e) { toast(e.message, true); }
    setBusy(false);
  };
  const backup = async () => {
    setBusy(true);
    try {
      const r = await api("/excel/backup", { method: "POST", body: {} });
      toast("پشتیبان تهیه شد: " + r.file);
      reload();
    } catch (e) { toast(e.message, true); }
    setBusy(false);
  };
  const createUnifiedBackup = async () => {
    setBusy(true);
    try {
      const response = await fetch("/api/backup/create", { method: "POST", headers: { "Content-Type": "application/json", "X-Session": localStorage.getItem(TOKEN_KEY) || "" }, body: JSON.stringify({ include: backupKinds }) });
      if (!response.ok) throw new Error((await response.json()).detail || "ساخت پشتیبان ناموفق بود.");
      const blob = await response.blob();
      const url = URL.createObjectURL(blob), link = document.createElement("a");
      link.href = url; link.download = "backup.zip"; link.click(); URL.revokeObjectURL(url);
      const savedPath = response.headers.get("X-Backup-Path") || "";
      setBackupPath(savedPath);
      toast(savedPath ? "پشتیبان ساخته شد: " + savedPath : "پشتیبان ساخته و دانلود شد.");
    } catch (e) { toast(e.message, true); } finally { setBusy(false); }
  };
  const restoreBackup = async (event) => {
    const file = event.target.files[0]; if (!file) return;
    if (!confirm("اطلاعات انتخاب‌شده جایگزین داده‌های فعلی می‌شوند. ادامه می‌دهید؟")) { event.target.value = ""; return; }
    setBusy(true);
    try {
      const response = await fetch("/api/backup/restore", { method: "POST", headers: { "Content-Type": "application/zip", "X-Session": localStorage.getItem(TOKEN_KEY) || "" }, body: await file.arrayBuffer() });
      const result = await response.json(); if (!response.ok) throw new Error(result.detail || "بازیابی ناموفق بود.");
      toast("بازیابی انجام شد؛ برنامه را یک‌بار اجرا مجدد کنید.");
    } catch (e) { toast(e.message, true); } finally { setBusy(false); event.target.value = ""; }
  };

  if (loading || error || !data) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;
  if (data.setup_required) return html`<section className="card setup-card"><h2>راه‌اندازی فایل اکسل لازم است</h2>
    <p>${data.message || "فایل اکسل هنوز پیکربندی نشده است."}</p>
    <p>برای شروع، مدیر سیستم باید مسیر/فایل اکسل را در محیط برنامه تنظیم کند و سپس برنامه را اجرا یا همگام‌سازی کند. تا زمان آماده‌شدن فایل، دانلود و همگام‌سازی در دسترس نیست.</p>
    <button className="btn ghost" onClick=${reload}>بررسی دوباره وضعیت</button></section>`;
  return html`
    ${data.external_modified && html`<div className="warn-box">
      <b>تغییر خارجی شناسایی شد!</b> فایل اکسل خارج از برنامه تغییر کرده است.
      تا همگام‌سازی مجدد، اعمال هیچ درخواستی مجاز نیست. پس از بررسی فایل،
      دکمه «همگام‌سازی مجدد» را بزنید.
    </div>`}
    <div className="grid">
      <div className="stat"><div className="num">${faDigits(data.rows)}</div>
        <div className="lbl">تعداد مشتریان در فایل</div></div>
      <div className="stat"><div className="num">${faDigits(Math.round(data.size / 1024))} KB</div>
        <div className="lbl">حجم فایل</div></div>
      <div className="stat"><div className="num" style=${{ fontSize: "15px" }}>${formatJalaliDateTime(data.mtime)}</div>
        <div className="lbl">آخرین تغییر فایل</div></div>
      <div className="stat"><div className="num" style=${{ fontSize: "15px" }}>${formatJalaliDateTime(data.last_sync)}</div>
        <div className="lbl">آخرین همگام‌سازی</div></div>
    </div>
    <div className="card">
      <h2>پشتیبان یکپارچه</h2>
      <p className="note">نوع اطلاعات موردنظر را انتخاب کنید. فایل ZIP شامل مشتریان، تنظیمات برنامه و پایگاه‌داده خواهد بود.</p>
      <div className="backup-options">
        ${[["customers", "اطلاعات مشتریان"], ["settings", "تنظیمات برنامه"], ["database", "پایگاه‌داده"]].map(([key, label]) => html`<label className="backup-option" key=${key}><span>${label}</span><input type="checkbox" checked=${backupKinds.includes(key)} onChange=${(e) => setBackupKinds(e.target.checked ? [...backupKinds, key] : backupKinds.filter((item) => item !== key))} /></label>`)}
      </div>
      <div className="row" style=${{ marginTop: "10px" }}>
        <button className="btn" disabled=${busy || !backupKinds.length} onClick=${createUnifiedBackup}>ساخت و دانلود پشتیبان</button>
        <button className="btn ghost" disabled=${busy} onClick=${() => restoreRef.current?.click()}>بارگذاری و بازیابی پشتیبان</button>
        <input ref=${restoreRef} hidden type="file" accept=".zip" onChange=${restoreBackup} />
      </div>
      ${backupPath && html`<p className="note">مسیر ذخیره‌شده: <bdi dir="ltr">${backupPath}</bdi></p>`}
      <p className="note">پس از بازیابی تنظیمات یا پایگاه‌داده، برای اعمال کامل تغییرات، برنامه را مجدداً اجرا کنید.</p>
    </div>
    <div className="card">
      <h2>نسخه‌های پشتیبان (${faDigits(backups.length)})</h2>
      <div className="table-wrap" role="region" aria-label="جدول؛ در موبایل افقی پیمایش کنید" tabIndex="0"><table><thead><tr><th>فایل</th><th>زمان</th><th>حجم</th></tr></thead>
      <tbody>
        ${backups.map((b) => html`<tr key=${b.file}>
          <td>${b.file}</td><td>${formatJalaliDateTime(b.mtime)}</td>
          <td>${faDigits(Math.round(b.size / 1024))} KB</td></tr>`)}
      </tbody></table></div>
      ${backups.length === 0 && html`<${Empty} text="پشتیبانی موجود نیست." />`}
    </div>`;
}

/* ---------------- تنظیمات سیستم (فقط مدیر ارشد) ---------------- */
const EFFECT_LABEL = {
  live: "بی‌درنگ اعمال می‌شود",
  bot: "با راه‌اندازی مجدد ربات",
  app: "با اجرای مجدد برنامه",
};

function fmtUptime(sec) {
  if (!sec || sec < 0) return "—";
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60);
  if (h > 0) return h + " ساعت و " + m + " دقیقه";
  if (m > 0) return m + " دقیقه";
  return sec + " ثانیه";
}

function SettingsTip({ text }) {
  return html`<span className="settings-tip">
    <button type="button" className="settings-tip-trigger" aria-label=${"راهنما: " + text}>؟</button>
    <span className="settings-tip-text" aria-hidden="true">${text}</span>
  </span>`;
}

function SettingsPage({ me, toast, focusSection }) {
  const [data, loading, reload, error] = useFetch("/settings", [], (m) => toast(m, true));
  const updateSectionRef = useRef(null);
  const updateActionRef = useRef(null);
  const [update, setUpdate] = useState(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [updateProgress, setUpdateProgress] = useState(null);
  const [updateConfirm, setUpdateConfirm] = useState(false);
  const checkUpdate = async () => {
    setCheckingUpdate(true);
    try { setUpdate(await api("/updates/check")); } catch (e) { toast(e.message, true); }
    finally { setCheckingUpdate(false); }
  };
  const applyUpdate = async () => {
    setUpdateConfirm(true);
  };
  const startUpdate = async () => {
    setUpdateConfirm(false);
    setCheckingUpdate(true);
    setUpdateProgress({ stage: "starting", percent: 0, message: "در حال آغاز بروزرسانی" });
    toast("در حال دریافت فایل‌های جدید از گیت...");
    const timer = setInterval(async () => {
      try { setUpdateProgress(await api("/updates/progress")); } catch (_) { /* keep current progress */ }
    }, 500);
    try {
      const res = await api("/updates/apply", { method: "POST", body: {} });
      setUpdateProgress({ stage: "complete", percent: 100, message: "بروزرسانی با موفقیت انجام شد" });
      if (res.restarting) {
        toast("بروزرسانی انجام شد؛ برنامه در حال راه‌اندازی مجدد است...");
      } else {
        toast(res.updated ? "بروزرسانی انجام شد." : "برنامه به‌روز است.");
        setCheckingUpdate(false);
      }
    } catch (e) { toast(e.message, true); setUpdateProgress({ stage: "failed", percent: 0, message: e.message }); setCheckingUpdate(false); }
    finally { clearInterval(timer); }
  };
  const [form, setForm] = useState(null);
  const [token, setToken] = useState("");
  const [adminPass, setAdminPass] = useState("");
  const [busy, setBusy] = useState(false);
  const [testRes, setTestRes] = useState(null);
  const [testing, setTesting] = useState(false);
  const [restarting, setRestarting] = useState("");

  useEffect(() => {
    if (data && !form) {
      const v = data.values;
      setForm({
        BOT_API_BASE: v.BOT_API_BASE || "https://tapi.bale.ai",
        BOT_ENABLED: !!v.BOT_ENABLED,
        PANEL_HOST: v.PANEL_HOST,
        PANEL_PORT: v.PANEL_PORT,
        PANEL_OPEN_BROWSER: v.PANEL_OPEN_BROWSER ?? true,
        PANEL_LOCAL_GUEST: v.PANEL_LOCAL_GUEST ?? true,
        PANEL_ALLOWED_NETWORKS: v.PANEL_ALLOWED_NETWORKS || "",
        SESSION_HOURS: v.SESSION_HOURS,
        MAX_BACKUPS: v.MAX_BACKUPS,
        PANEL_ADMIN_USER: v.PANEL_ADMIN_USER,
      });
    }
  }, [data]);

  useEffect(() => {
    if (!String(focusSection || "").startsWith("update") || !data || !updateSectionRef.current) return;
    const section = updateSectionRef.current;
    const action = updateActionRef.current;
    section.scrollIntoView({ behavior: "smooth", block: "center" });
    if (action) action.focus({ preventScroll: true });
  }, [focusSection, data]);

  if (loading || error || !data || !form) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;
  const v = data.values;
  const defs = data.defs || {};
  const set = (k, val) => setForm({ ...form, [k]: val });
  const hint = (key) => {
    const { hint: text, effect } = defs[key] || {};
    return [text, EFFECT_LABEL[effect] || effect].filter(Boolean).join(" · ");
  };
  const tip = (text) => text && html`<${SettingsTip} text=${text} />`;

  const save = async () => {
    setBusy(true);
    try {
      const body = { ...form };
      if (token.trim()) body.BOT_TOKEN = token.trim();
      if (adminPass) body.PANEL_ADMIN_PASSWORD = adminPass;
      const res = await api("/settings", { method: "PUT", body });
      if (res.restart_required) {
        toast("ذخیره شد. برای اعمال میزبان/درگاه، «اجرای مجدد برنامه» را بزنید.", true);
      } else if (res.bot_restarting) {
        toast("ذخیره شد؛ ربات بله با تنظیمات جدید راه‌اندازی مجدد می‌شود.");
      } else {
        toast("تنظیمات ذخیره شد.");
      }
      setToken(""); setAdminPass(""); setTestRes(null);
      reload();
    } catch (e) { toast(e.message, true); }
    setBusy(false);
  };

  const testBot = async () => {
    setTesting(true); setTestRes(null);
    try {
      const body = token.trim() ? { token: token.trim() } : {};
      const res = await api("/settings/bot-test", { method: "POST", body });
      setTestRes({ ok: true, text: "متصل شد: " + (res.bot_name || res.bot_username || ("شناسه " + res.bot_id)) });
    } catch (e) {
      setTestRes({ ok: false, text: e.message });
    }
    setTesting(false);
  };

  const restartBot = async () => {
    if (!confirm("ربات بله راه‌اندازی مجدد شود؟ برای چند ثانیه پیام‌ها را دریافت نمی‌کند.")) return;
    setRestarting("bot");
    try {
      await api("/settings/bot-restart", { method: "POST", body: {} });
      toast("راه‌اندازی مجدد ربات آغاز شد.");
      setTimeout(reload, 1500);
    } catch (e) { toast(e.message, true); }
    setRestarting("");
  };

  const restartApp = async () => {
    if (!confirm("کل برنامه اجرای مجدد شود؟ پنل چند ثانیه قطع می‌شود و سپس با تنظیمات جدید برمی‌گردد.")) return;
    setRestarting("app");
    try {
      await api("/settings/app-restart", { method: "POST", body: {} });
      toast("اجرای مجدد برنامه آغاز شد؛ چند ثانیه صبر کنید و صفحه را نوسازی کنید.");
    } catch (e) { toast(e.message, true); setRestarting(""); }
  };

  const h = data.bot_health;
  const acc = data.access;

  const saveButton = html`<button type="button" className="btn" disabled=${busy} onClick=${save}>
    ${busy ? "در حال ذخیره..." : "ذخیره تنظیمات"}</button>`;

  return html`<div className="settings-grid">
    <div className="toolbar settings-save settings-save-top">${saveButton}</div>
    <div className="settings-status">
    <div className="card">
      <h2>سلامت ربات بله ${tip([
        h && "مدت فعالیت: " + fmtUptime(h.uptime_seconds),
        h && "پیام‌های دریافت‌شده: " + h.updates_seen,
        v.BOT_TOKEN.set && "توکن ثبت‌شده: " + v.BOT_TOKEN.masked,
      ].filter(Boolean).join(" · "))}</h2>
      <div className="row" style=${{ alignItems: "center", flexWrap: "wrap", gap: "10px" }}>
        <${Chip} type=${data.bot_running ? "on" : "off"}
          text=${data.bot_running ? "در حال اجرا" : (v.BOT_TOKEN.set ? "خاموش" : "بدون توکن (فقط پنل)")} />
      </div>
      ${h && h.last_error && html`<div className="warn-box" style=${{ marginTop: "8px" }}>
        آخرین خطا: ${h.last_error.text}</div>`}
      <div className="row" style=${{ marginTop: "10px" }}>
        <button className="btn ghost" disabled=${!v.BOT_TOKEN.set || restarting}
                onClick=${restartBot}>
          ${restarting === "bot" ? "در حال راه‌اندازی..." : "راه‌اندازی مجدد ربات"}</button>
      </div>
    </div>

    <div className="card">
      <h2>وضعیت دسترسی به پنل ${tip("نشانی‌های فعلی باز کردن پنل")}</h2>
      <div>
        ${(acc.urls || []).map((u) => html`<code key=${u} dir="ltr"
          style=${{ display: "inline-block", margin: "0 0 4px 8px" }}>${u}</code>`)}
      </div>
      ${acc.restart_required && html`<div className="warn-box" style=${{ marginTop: "8px" }}>
        میزبان/درگاه جدید ذخیره شده ولی هنوز اعمال نشده؛ پس از اجرای مجدد، پنل روی این
        نشانی‌ها باز می‌شود:
        ${(acc.urls_after_restart || []).map((u) => (" " + u))}
      </div>`}
      <div className="row" style=${{ marginTop: "10px" }}>
        <button className="btn ghost" disabled=${!!restarting}
                onClick=${restartApp}>
          ${restarting === "app" ? "در حال اجرای مجدد..." : "اجرای مجدد برنامه"}</button>
        <span className="note" style=${{ alignSelf: "center" }}>
          نسخه ${faDigits(data.version)}
        </span>
      </div>
    </div>

    <div className=${"card settings-update-card" + (String(focusSection || "").startsWith("update") ? " settings-focus" : "")} ref=${updateSectionRef} tabIndex="-1">
      <h2>بروزرسانی برنامه ${tip("فایل‌های تغییرکرده از مخزن گیت‌هاب (شاخه main) دریافت و جایگزین می‌شوند؛ سپس برنامه دوباره اجرا می‌شود. پوشه‌های DATA، logs و فایل config/.env دست نمی‌خورند.")}</h2>
      <div className="row">
        ${update && !update.up_to_date && html`<button className="btn" disabled=${checkingUpdate} onClick=${applyUpdate}>دریافت و نصب بروزرسانی (${faDigits((update.changes || []).length)} فایل)</button>`}
        <button ref=${updateActionRef} className="btn ghost" disabled=${checkingUpdate} onClick=${checkUpdate}>
          ${checkingUpdate ? "در حال بررسی…" : "بررسی آخرین نسخه"}
        </button>
        ${update && html`<span className="note">نسخه فعلی: ${faDigits(update.current)} · آخرین نسخه: ${faDigits(update.latest)}</span>`}
      </div>
      ${update && update.up_to_date && html`<p className="note">این نسخه آخرین نسخه است.</p>`}
      ${update && !update.up_to_date && html`<div className="note" style=${{ marginTop: "8px" }}>
        فایل‌های تغییرکرده: ${(update.changes || []).map((c) => html`<code key=${c.path} dir="ltr" style=${{ marginInlineEnd: "6px" }}>${c.status} ${c.path}</code>`)}
      </div>`}
      ${updateProgress && checkingUpdate && html`<div className="update-progress" role="status" aria-live="polite" style=${{ marginTop: "12px" }}>
        <div className="note">${updateProgress.message || "در حال بروزرسانی…"} · ${faDigits(updateProgress.percent || 0)}٪</div>
        <progress max="100" value=${updateProgress.percent || 0} style=${{ width: "100%", marginTop: "6px" }}></progress>
      </div>`}
    </div>
    ${updateConfirm && html`<${Modal} title="تأیید بروزرسانی" onClose=${() => setUpdateConfirm(false)}>
      <p>فایل‌های تغییرکرده دریافت و جایگزین می‌شوند و برنامه پس از نصب دوباره راه‌اندازی خواهد شد.</p>
      <div className="foot">
        <button type="button" className="btn" onClick=${startUpdate}>دریافت و نصب بروزرسانی</button>
        <button type="button" className="btn ghost" onClick=${() => setUpdateConfirm(false)}>انصراف</button>
      </div>
    <//>`}
    </div>

    <div className="card">
      <h2>ربات بله ${tip("ذخیره توکن و فعال یا غیرفعال کردن ربات بی‌درنگ اعمال می‌شود. پنل وب بدون توکن هم کار می‌کند.")}</h2>
      <div className="form-grid">
        <div className="field"><label>توکن ربات</label>
          <input type="password" value=${token} placeholder=${v.BOT_TOKEN.set
            ? "ثبت شده — برای تغییر، توکن جدید را بنویسید" : "توکن را اینجا بچسبانید"}
            onChange=${(e) => setToken(e.target.value)} />
          ${v.BOT_TOKEN.set && html`<button className="btn ghost sm" style=${{ marginTop: "6px" }}
            disabled=${busy} onClick=${async () => {
              if (!confirm("توکن حذف شود؟ ربات خاموش می‌شود.")) return;
              try {
                await api("/settings", { method: "PUT", body: { clear_token: true } });
                toast("توکن حذف شد."); setToken(""); reload();
              } catch (e) { toast(e.message, true); }
            }}>حذف توکن</button>`}
        </div>
        <div className="field"><label>ربات فعال باشد؟</label>${tip(hint("BOT_ENABLED"))}
          <select value=${form.BOT_ENABLED ? "1" : "0"}
                  onChange=${(e) => set("BOT_ENABLED", e.target.value === "1")}>
            <option value="1">فعال</option>
            <option value="0">غیرفعال</option>
          </select>
        </div>
        <div className="field"><label>نشانی سرویس بله</label>${tip(hint("BOT_API_BASE"))}
          <input value=${form.BOT_API_BASE}
                 onChange=${(e) => set("BOT_API_BASE", e.target.value)} />
        </div>
      </div>
      <div className="row" style=${{ marginTop: "10px" }}>
        <button className="btn ghost" disabled=${testing} onClick=${testBot}>
          ${testing ? "در حال آزمون..." : "آزمون اتصال ربات"}</button>
        ${testRes && html`<span className=${testRes.ok ? "note" : "login-err"}
          style=${{ alignSelf: "center" }}>${testRes.text}</span>`}
      </div>
    </div>

    <div className="card">
      <h2>پنل وب ${tip("پیش از فعال کردن شبکه، رمز مدیر را تغییر دهید و برای هر کاربر حساب جداگانه بسازید. ورود در حالت شبکه الزامی است. تغییر میزبان و درگاه پس از اجرای مجدد اعمال می‌شود.")}</h2>
      <div className="row">
        <button type="button" className="btn ghost sm" onClick=${() => set("PANEL_HOST", "127.0.0.1")}>فقط همین رایانه</button>
        <button type="button" className="btn ghost sm" onClick=${() => {
          setForm({ ...form, PANEL_HOST: "0.0.0.0", PANEL_OPEN_BROWSER: false });
        }}>اجرا روی سرور شبکه</button>
      </div>
      <div className="form-grid">
        <div className="field"><label>میزبان پنل</label>${tip(hint("PANEL_HOST"))}
          <input value=${form.PANEL_HOST}
                 onChange=${(e) => set("PANEL_HOST", e.target.value)} />
        </div>
        <div className="field"><label>درگاه (پورت)</label>${tip([hint("PANEL_PORT"), "پیش از ذخیره، آزاد بودن پورت جدید بررسی می‌شود."].filter(Boolean).join(" · "))}
          <input value=${form.PANEL_PORT}
                 onChange=${(e) => set("PANEL_PORT", e.target.value)} />
        </div>
        <div className="field"><label>IPها و شبکه‌های مجاز</label>${tip("با کاما جدا کنید. اگر خالی باشد، برنامه محدودیت IP اضافه نمی‌کند.")}
          <input dir="ltr" value=${form.PANEL_ALLOWED_NETWORKS} placeholder="192.168.1.0/24, 192.168.2.10"
                 onChange=${(e) => set("PANEL_ALLOWED_NETWORKS", e.target.value)} />
        </div>
        <div className="field"><label>مدت اعتبار نشست ورود (ساعت)</label>${tip(hint("SESSION_HOURS"))}
          <input value=${form.SESSION_HOURS}
                 onChange=${(e) => set("SESSION_HOURS", e.target.value)} />
        </div>
      </div>
      <div className="row">
        <label><input type="checkbox" checked=${form.PANEL_OPEN_BROWSER}
          onChange=${(e) => set("PANEL_OPEN_BROWSER", e.target.checked)} /> باز کردن مرورگر هنگام اجرا</label>
        <label><input type="checkbox" checked=${form.PANEL_LOCAL_GUEST}
          onChange=${(e) => set("PANEL_LOCAL_GUEST", e.target.checked)} /> ورود مهمان در حالت فقط همین رایانه</label>
      </div>
      ${acc.windows_firewall && html`<div className="row">
        <a className="btn ghost sm" href="/api/settings/firewall-script" download>دریافت فایل تنظیم فایروال ویندوز</a>
        ${tip("پس از ذخیره، فایل را روی سرور با PowerShell و دسترسی مدیر اجرا کنید. اگر IP مشخص نکرده باشید، فقط شبکهٔ محلی در فایروال مجاز می‌شود.")}
      </div>`}
    </div>

    <div className="card">
      <h2>مدیر ارشد اولیه ${tip("این مقادیر فقط هنگام ساخت اولین مدیر استفاده می‌شوند. برای تغییر گذرواژه از «مدیریت مدیران» استفاده کنید.")}</h2>
      <div className="form-grid">
        <div className="field"><label>نام کاربری مدیر اولیه</label>${tip(hint("PANEL_ADMIN_USER"))}
          <input value=${form.PANEL_ADMIN_USER}
                 onChange=${(e) => set("PANEL_ADMIN_USER", e.target.value)} />
        </div>
        <div className="field"><label>گذرواژه مدیر اولیه</label>${tip(hint("PANEL_ADMIN_PASSWORD"))}
          <input type="password" value=${adminPass}
                 placeholder=${v.PANEL_ADMIN_PASSWORD.set
                   ? "ثبت شده — برای تغییر، گذرواژه جدید را بنویسید" : "حداقل ۶ نویسه"}
                 onChange=${(e) => setAdminPass(e.target.value)} />
        </div>
      </div>
    </div>

    <div className="card">
      <h2>فایل اکسل ${tip("پیش از هر تغییر تأییدشده، نسخه پشتیبان تهیه می‌شود. نسخه‌های مازاد بر سقف تعیین‌شده به‌طور خودکار پاک می‌شوند.")}</h2>
      <div className="form-grid">
        <div className="field"><label>حداکثر تعداد نسخه پشتیبان</label>${tip(hint("MAX_BACKUPS"))}
          <input value=${form.MAX_BACKUPS}
                 onChange=${(e) => set("MAX_BACKUPS", e.target.value)} />
        </div>
      </div>
    </div>

    <div className="toolbar settings-save settings-save-bottom">
      ${saveButton}
      ${tip("همه مقادیر در فایل " + data.env_path + " ذخیره می‌شوند.")}
    </div>
    </div>`;
}

/* ---------------- پیام‌رسانی به فروشندگان ---------------- */
function MessagesPage({ me, toast }) {
  const [sellers, loading, reload, error] = useFetch("/sellers", [], (m) => toast(m, true));
  const [text, setText] = useState("");
  const [target, setTarget] = useState("all");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);

  const send = async () => {
    if (!text.trim()) return toast("متن پیام را بنویسید.", true);
    const recipients = target === "all" ? linked : linked.filter((s) => String(s.code) === String(target));
    const count = recipients.length, connected = recipients.filter((s) => s.bale_chat_id).length;
    if (!confirm("پیام برای " + faDigits(count) + " فروشندهٔ مشمول ارسال می‌شود؛ " + faDigits(connected) + " حساب بله متصل و " + faDigits(count-connected) + " حساب بدون اتصال است. ادامه می‌دهید؟")) return;
    setBusy(true); setResult(null);
    try {
      const res = await api("/messages/send", {
        method: "POST",
        body: { text: text.trim(), seller_code: target === "all" ? "" : target },
      });
      setResult(res);
      toast("پیام به " + faDigits(res.sent.length) + " فروشنده ارسال شد.");
    } catch (e) { toast(e.message, true); }
    setBusy(false);
  };

  const linked = (sellers && sellers.items || [])
    .filter((s) => s.status === "approved");
  if (loading || error || !sellers) return html`<${FetchState} loading=${loading || !error} error=${error} retry=${reload} />`;

  return html`
    <div className="card">
      <h2>ارسال پیام به فروشندگان از طریق ربات بله</h2>
      <p className="note">
        پیام از سوی ربات به گفتگوی بله فروشندگان ارسال می‌شود؛ فقط فروشندگانی
        که «حساب بله» خود را با ربات متصل کرده‌اند پیام را دریافت می‌کنند.
        ثبت ارسال در «تاریخچه عملیات» انجام می‌شود.
      </p>
      <div className="field" style=${{ maxWidth: "360px" }}>
        <label>گیرنده</label>
        <select value=${target} onChange=${(e) => setTarget(e.target.value)}>
          <option value="all">همه فروشندگان فعال</option>
          ${linked.map((s) => html`<option key=${s.code} value=${s.code}>
            ${s.display_name || faDigits(s.code)} (${faDigits(s.code)})</option>`)}
        </select>
      </div>
      <div className="field" style=${{ marginTop: "10px" }}>
        <label>متن پیام</label>
        <textarea rows="5" maxLength="3000" value=${text}
          placeholder="مثلاً: جلسه فردا ساعت ۱۰ صبح برگزار می‌شود."
          onChange=${(e) => setText(e.target.value)} />
        <div className="field-hint">${faDigits(text.length)} / ${faDigits(3000)} نویسه</div>
      </div>
      <p className="note">مشمولان انتخاب فعلی: ${faDigits((target === "all" ? linked : linked.filter((s) => String(s.code) === String(target))).length)} فروشنده.</p>
      <div className="row" style=${{ marginTop: "10px" }}>
        <button className="btn" disabled=${busy || !text.trim()} onClick=${send}>
          ${busy ? "در حال ارسال..." : "ارسال پیام"}</button>
      </div>
      ${result && html`
        <div className="note" style=${{ marginTop: "12px" }}>
          ارسال‌شده به: ${result.sent.length ? faDigits(result.sent.join("، ")) : "—"}
          ${result.no_chat > 0 && html`<br/>بدون حساب بله متصل: ${faDigits(result.no_chat)} نفر`}
          ${result.failed.length > 0 && html`<br/>
            ناموفق: ${result.failed.map((f) => faDigits(f.code) + " (" + f.why + ")").join("، ")}`}
        </div>`}
    </div>`;
}

/* ---------------- چیدمان اصلی ---------------- */
const NAV_ICON_PATHS = {
  dashboard: ["M3 3h8v8H3z M13 3h8v5h-8z M13 10h8v11h-8z M3 13h8v8H3z"],
  pending: ["M12 8v4l2.5 1.5", "M21 12a9 9 0 1 1-2.64-6.36", "M21 3v6h-6"],
  archive: ["M3 4h18v4H3z", "M5 8v12h14V8", "M9 12h6"],
  sellers: ["M3 10h18", "M5 10l1-6h12l1 6", "M5 10v10h14V10", "M9 20v-6h6v6"],
  routes: ["M6 4a2 2 0 1 0 0 .01", "M18 20a2 2 0 1 0 0 .01", "M8 5h4a4 4 0 0 1 4 4v2a4 4 0 0 0 4 4", "M6 6v12a2 2 0 0 0 2 2"],
  admins: ["M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2", "M10 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8", "M17 8l2 2 4-4"],
  customers: ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8", "M20 21v-2a4 4 0 0 0-3-3.87", "M16 3.13a4 4 0 0 1 0 7.75"],
  reports: ["M4 19V5", "M4 19h17", "M8 16v-4", "M13 16V7", "M18 16v-7"],
  messages: ["M21 11.5a8.5 8.5 0 0 1-12.8 7.3L3 21l1.9-5.2A8.5 8.5 0 1 1 21 11.5z", "M8 11h8", "M8 15h5"],
  history: ["M3 12a9 9 0 1 0 2.64-6.36L3 8", "M3 3v5h5", "M12 7v5l3 2"],
  logs: ["M6 3h9l4 4v14H6z", "M15 3v5h4", "M9 12h7", "M9 16h7"],
  excel: ["M6 3h9l4 4v14H6z", "M15 3v5h4", "M9 12l4 6", "M13 12l-4 6"],
  settings: ["M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", "M19.4 15a1.7 1.7 0 0 0 .34 1.88l.06.06-1.7 2.94-.08-.03a1.7 1.7 0 0 0-1.86.35l-.06.06h-3.4l-.02-.08a1.7 1.7 0 0 0-1.35-1.35l-.08-.02-1.7-2.94.06-.06A1.7 1.7 0 0 0 9.95 14l-.08-.02v-3.4l.08-.02a1.7 1.7 0 0 0 1.35-1.35l.02-.08 2.94-1.7.06.06a1.7 1.7 0 0 0 1.88.34l.06-.03 2.94 1.7-.03.08a1.7 1.7 0 0 0 .35 1.86l.06.06v3.4z"],
};

function NavIcon({ name }) {
  return html`<svg className="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    ${(NAV_ICON_PATHS[name] || NAV_ICON_PATHS.dashboard).map((d, i) => html`<path key=${i} d=${d} />`)}
  </svg>`;
}

const PAGES = [
  { id: "dashboard", label: "داشبورد", icon: "dashboard", comp: Dashboard },
  { id: "pending", label: "درخواست‌های در انتظار", icon: "pending", comp: null },
  { id: "archive", label: "آرشیو درخواست‌ها", icon: "archive", comp: null },
  { id: "sellers", label: "مدیریت فروشندگان", icon: "sellers", comp: SellersPage },
  { id: "routes", label: "مسیرها و تخصیص‌ها", icon: "routes", comp: RoutesPage },
  { id: "admins", label: "مدیریت مدیران", icon: "admins", comp: AdminsPage },
  { id: "customers", label: "مدیریت مشتریان", icon: "customers", comp: CustomersPage },
  { id: "reports", label: "گزارش عملکرد فروشندگان", icon: "reports", comp: ReportsPage },
  { id: "messages", label: "پیام‌رسانی به فروشندگان", icon: "messages", comp: MessagesPage },
  { id: "history", label: "تاریخچه عملیات", icon: "history", comp: HistoryPage },
  { id: "logs", label: "لاگ‌های برنامه", icon: "logs", comp: LogsPage },
  { id: "excel", label: "فایل اکسل و پشتیبان‌ها", icon: "excel", comp: ExcelPage },
  { id: "settings", label: "تنظیمات سیستم", icon: "settings", comp: SettingsPage, seniorOnly: true },
];

const NAV_GROUPS = [
  { label: "گردش درخواست‌ها", icon: "pending", ids: ["pending", "archive"] },
  { label: "پایگاه دانش", icon: "customers", ids: ["sellers", "routes", "customers"] },
  { label: "گزارش و سوابق", icon: "reports", ids: ["reports", "history", "logs"] },
  { label: "ارتباطات", icon: "messages", ids: ["messages"] },
  { label: "مدیریت سیستم", icon: "settings", ids: ["excel", "admins", "settings"] },
];

function App() {
  const [me, setMe] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [page, setPage] = useState("dashboard");
  const [settingsFocus, setSettingsFocus] = useState("");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [openNavGroup, setOpenNavGroup] = useState("");
  const [pendingCount, setPendingCount] = useState(0);
  const [exitState, setExitState] = useState("");
  const toast = useToast();
  const localPanel = ["localhost", "[::1]"].includes(location.hostname)
    || /^127(?:\.\d{1,3}){3}$/.test(location.hostname);
  const exitApp = async () => {
    setExitState("pending");
    try {
      await api("/settings/app-exit", { method: "POST", body: { confirmed: true } });
      setExitState("done");
      window.close();
    } catch (error) {
      setExitState("confirm");
      toast.show(error.status === 404 || error.status === 405
        ? "نسخهٔ در حال اجرای برنامه از خروج پشتیبانی نمی‌کند. برنامه را با Ctrl+C متوقف و دوباره اجرا کنید."
        : error.message, true);
    }
  };

  useEffect(() => {
    api("/me").then((r) => {
      if (r.authenticated && r.username) setMe({ username: r.username, role: r.role, display_name: r.display_name, is_guest: false });
      else if (r.is_guest) setMe({ role: "senior", display_name: "حالت محلی (مهمان)", is_guest: true });
      else setMe(null);
    }).catch((e) => { if (e.status === 401) setMe(null); else setMe(null); })
      .finally(() => setAuthLoading(false));
  }, []);

  useEffect(() => {
    const root = document.getElementById("root");
    if (!root) return;
    let serial = 0;
    const connectLabels = (node) => {
      const fields = [];
      if (node.matches && node.matches(".field")) fields.push(node);
      if (node.querySelectorAll) fields.push(...node.querySelectorAll(".field"));
      fields.forEach((field) => {
        const label = field.querySelector("label");
        const control = field.querySelector("input,select,textarea");
        if (label && control && !label.htmlFor) {
          if (!control.id) control.id = "cm-field-" + (++serial);
          label.htmlFor = control.id;
        }
      });
    };
    connectLabels(root);
    const observer = new MutationObserver((records) => records.forEach((record) =>
      record.addedNodes.forEach((node) => { if (node.nodeType === 1) connectLabels(node); })));
    observer.observe(root, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!me) return;
    const tick = () => api("/stats")
      .then((s) => setPendingCount(s.pending_count)).catch(() => {});
    tick();
    const timer = setInterval(tick, 15000);
    return () => clearInterval(timer);
  }, [me, page]);

  const doLogin = () => {
    api("/me").then((r) => {
      if (r.authenticated && r.username) setMe({ username: r.username, role: r.role, display_name: r.display_name, is_guest: false });
      else setMe(null);
    }).catch(() => setMe(null));
  };
  const doLogout = async () => {
    try { await api("/logout", { method: "POST", body: {} }); } catch (e) { if (e.status !== 401) toast.show(e.message, true); }
    localStorage.removeItem(TOKEN_KEY); setMe(null);
  };

  useEffect(() => {
    if (!me) return;
    // اگر نقش عوض شد و صفحه فعلی (مثلاً تنظیمات) برای این نقش مجاز نیست
    const vis = me.role === "senior" ? PAGES : PAGES.filter((p) => !p.seniorOnly);
    if (!vis.some((p) => p.id === page)) setPage("dashboard");
  }, [me, page]);

  if (authLoading) return html`<div className="login-wrap"><div className="login-card">
    <${AppIcon} className="login-mark" />در حال اتصال به پنل...
  </div></div>`;
  if (!me) return html`<${Login} onLogin=${doLogin} />${toast.node}`;

  const visiblePages = me.role === "senior"
    ? PAGES
    : PAGES.filter((p) => !p.seniorOnly);
  const dashboardPage = visiblePages.find((p) => p.id === "dashboard");
  const dashboardNav = dashboardPage && html`<button type="button"
    className=${"nav-item nav-dashboard" + (page === dashboardPage.id ? " active" : "")}
    aria-current=${page === dashboardPage.id ? "page" : undefined}
    onClick=${() => { setPage(dashboardPage.id); setMobileNavOpen(false); }}>
    <${NavIcon} name=${dashboardPage.icon} /><span className="nav-label">${dashboardPage.label}</span>
  </button>`;
  const nav = [dashboardNav, ...NAV_GROUPS.map((group) => {
    const groupPages = group.ids.map((id) => visiblePages.find((p) => p.id === id))
      .filter(Boolean);
    if (!groupPages.length) return null;
    const expanded = openNavGroup === group.label;
    return html`<section className=${"nav-group" + (expanded ? " expanded" : "")}
      key=${group.label}>
      <button type="button" className="nav-group-toggle"
        aria-expanded=${expanded}
        onClick=${() => setOpenNavGroup(expanded ? "" : group.label)}>
        <span className="nav-group-caption">
          <${NavIcon} name=${group.icon} />
          <span className="nav-group-title">${group.label}</span>
          ${group.ids.includes("pending") && pendingCount > 0
            ? html`<span className="nav-group-badge" aria-label=${faDigits(pendingCount) + " درخواست در انتظار"}>${faDigits(pendingCount)}</span>`
            : null}
        </span>
        <span className="nav-chevron" aria-hidden="true"></span>
      </button>
      ${expanded && html`<div className="nav-submenu">
        ${groupPages.map((p) => html`<button key=${p.id} type="button"
          className=${"nav-item" + (page === p.id ? " active" : "")}
          aria-current=${page === p.id ? "page" : undefined}
          onClick=${() => { setPage(p.id); setOpenNavGroup(group.label); setMobileNavOpen(false); }}>
          <${NavIcon} name=${p.icon} />
          <span className="nav-label">${p.label}</span>
          ${p.id === "pending" && pendingCount > 0
            ? html`<span className="badge">${faDigits(pendingCount)}</span>` : null}
        </button>`)}
      </div>`}
    </section>`;
  })];

  let content;
  const pageDef = visiblePages.find((p) => p.id === page);
  if (page === "pending") content = html`<${RequestsPage} mode="pending" toast=${toast.show} />`;
  else if (page === "archive") content = html`<${RequestsPage} mode="archive" toast=${toast.show} />`;
  else {
    const comp = (pageDef || visiblePages[0]).comp;
    content = html`<${comp} me=${me} toast=${toast.show} focusSection=${page === "settings" ? settingsFocus : ""} />`;
  }

  const activePage = pageDef || visiblePages[0];
  const version = "1.3.1"; // هماهنگ با settings.APP_VERSION

  return html`<div className="layout">
    <div className="sidebar">
      <div className="sidebar-head">
        <div className="brand">
          <div className="brand-mark">
            <${AppIcon} className="brand-logo" />
          </div>
          <div><div className="brand-title">دراژه‌یار</div>
            <div className="brand-ver">مدیریت مشتریان و فروشندگان · نسخه ${faDigits(version)}</div></div>
        </div>
        <button type="button" className="mobile-nav-toggle"
          aria-expanded=${mobileNavOpen}
          onClick=${() => setMobileNavOpen(!mobileNavOpen)}>
          ${mobileNavOpen ? "بستن منو" : "فهرست منو"}
        </button>
      </div>
      <nav className=${"nav-scroll" + (mobileNavOpen ? " open" : "")}
        aria-label="منوی اصلی">${nav}</nav>
      <div className="sidebar-foot">
        <div className="sidebar-credit">
          <span>ایده و طراحی</span>
          <a className="sidebar-credit-link" href="https://ble.ir/aattaa" target="_blank" rel="noopener noreferrer" aria-label="پروفایل طراح در بله">
            <svg viewBox="50 0 40 40" aria-hidden="true"><path d="M72.2139 4.1563C72.2051 4.15482 72.1962 4.15433 72.1878 4.15285C71.9482 4.12031 71.707 4.09171 71.464 4.06952C71.3821 4.06213 71.2993 4.0572 71.2169 4.05079C71.0409 4.03747 70.8649 4.02465 70.6869 4.01726C70.5631 4.01183 70.4383 4.01035 70.3141 4.00789C70.2091 4.00592 70.1055 4 70 4C69.9522 4 69.9043 4.00247 69.8565 4.00296C69.8235 4.00345 69.7909 4.00148 69.7579 4.00197C69.6864 4.00296 69.6159 4.0074 69.5449 4.00937C69.4423 4.01233 69.3393 4.01529 69.2367 4.01972C69.1253 4.02515 69.0148 4.03205 68.9039 4.03994C68.8018 4.04684 68.7002 4.05374 68.5987 4.06262C68.4882 4.07248 68.3787 4.08382 68.2688 4.09565C68.1687 4.1065 68.0681 4.11686 67.9685 4.12968C67.859 4.14348 67.7506 4.15975 67.6416 4.17553C67.5425 4.19032 67.4434 4.20413 67.3452 4.22089C67.2368 4.23914 67.1298 4.25935 67.0223 4.27957C66.9247 4.29781 66.827 4.31556 66.7304 4.33578C66.6229 4.35797 66.5169 4.38262 66.4104 4.40727C66.3147 4.42897 66.2191 4.45017 66.1244 4.47384C66.0174 4.50046 65.9119 4.52955 65.8059 4.55815C65.7127 4.5833 65.619 4.60795 65.5268 4.63458C65.4212 4.66515 65.3172 4.69818 65.2132 4.73122C65.1215 4.75982 65.0297 4.78792 64.9385 4.818C64.835 4.85251 64.7324 4.88998 64.6299 4.92647C64.5396 4.95852 64.4494 4.98958 64.3601 5.02311C64.2576 5.06206 64.156 5.10348 64.0539 5.14441C63.9671 5.17941 63.8794 5.21294 63.7931 5.24943C63.69 5.29282 63.589 5.33917 63.4874 5.38453C63.4036 5.422 63.3192 5.458 63.2359 5.49695C63.1343 5.54428 63.0342 5.59507 62.9337 5.64438C62.8528 5.68431 62.7709 5.72277 62.6906 5.76419C62.5895 5.81646 62.4899 5.87119 62.3903 5.92542C62.3124 5.96783 62.2335 6.00826 62.1566 6.05165C62.054 6.10934 61.9539 6.16998 61.8528 6.23014C61.7803 6.27304 61.7074 6.31445 61.6359 6.35834C61.5269 6.42539 61.4204 6.49541 61.3129 6.56493C61.2513 6.60487 60.6329 7.02743 60.6329 7.02743C60.6329 7.02743 57.7178 4.80616 56.5547 4.20018C55.3915 3.59421 54 4.43834 54 5.74989V8.70336V19.6933C54 19.7983 54 19.9014 54 20C54 28.4822 60.6014 35.4182 68.9463 35.9615C68.9946 35.965 69.0424 35.9694 69.0908 35.9724C69.251 35.9813 69.4127 35.9847 69.574 35.9892C69.6741 35.9921 69.7727 35.9985 69.8733 35.9995C69.8945 35.9995 69.9157 35.9985 69.9369 35.9985C69.9581 35.9985 69.9793 36 70.001 36C70.1213 36 70.2396 35.9936 70.3595 35.9911C70.4941 35.9882 70.6292 35.9872 70.7633 35.9808C70.9033 35.9744 71.0424 35.9625 71.1814 35.9522C71.3141 35.9423 71.4467 35.9349 71.5784 35.9221C71.7164 35.9088 71.853 35.8896 71.9901 35.8728C72.1207 35.8565 72.2524 35.8422 72.3826 35.823C72.5182 35.8028 72.6518 35.7771 72.7864 35.754C72.9156 35.7313 73.0448 35.7106 73.173 35.6849C73.3071 35.6578 73.4392 35.6258 73.5719 35.5957C73.6981 35.5671 73.8248 35.54 73.9496 35.5084C74.0812 35.4749 74.2109 35.4364 74.3411 35.3999C74.4649 35.3649 74.5891 35.3324 74.7114 35.2949C74.8406 35.255 74.9673 35.2106 75.095 35.1677C75.2158 35.1273 75.3381 35.0883 75.4574 35.0449C75.5837 34.9991 75.7074 34.9488 75.8322 34.9C75.9505 34.8536 76.0698 34.8092 76.1872 34.7599C76.3105 34.7082 76.4313 34.652 76.5526 34.5972C76.6679 34.5455 76.7843 34.4957 76.8982 34.4409C77.018 34.3837 77.1354 34.3216 77.2532 34.2614C77.3661 34.2038 77.48 34.1485 77.591 34.0884C77.7069 34.0258 77.8198 33.9587 77.9337 33.8936C78.0436 33.8305 78.1551 33.7694 78.2636 33.7038C78.3765 33.6357 78.4864 33.5633 78.5974 33.4923C78.7034 33.4247 78.8109 33.3586 78.9154 33.2886C79.0249 33.2152 79.1309 33.1373 79.2384 33.0608C79.3409 32.9884 79.4445 32.9173 79.5451 32.8429C79.6506 32.764 79.7531 32.6812 79.8567 32.6003C79.9553 32.5229 80.0549 32.448 80.1516 32.3686C80.2541 32.2843 80.3532 32.196 80.4533 32.1092C80.547 32.0284 80.6427 31.949 80.7344 31.8656C80.833 31.7764 80.9282 31.6827 81.0248 31.591C81.1141 31.5062 81.2053 31.4229 81.2925 31.3356C81.3867 31.2414 81.4775 31.1438 81.5692 31.0471C81.6545 30.9579 81.7413 30.8706 81.8246 30.7794C81.9143 30.6808 82.0001 30.5787 82.0874 30.4777C82.1683 30.3845 82.2511 30.2933 82.3295 30.1981C82.4143 30.096 82.4947 29.99 82.5765 29.8855C82.6535 29.7879 82.7323 29.6922 82.8068 29.5926C82.8862 29.4866 82.9611 29.3771 83.0381 29.2692C83.1105 29.1676 83.185 29.0675 83.2545 28.9644C83.3295 28.854 83.3995 28.7401 83.472 28.6277C83.539 28.5231 83.6081 28.4206 83.6727 28.3146C83.7422 28.2007 83.8068 28.0833 83.8738 27.967C83.936 27.859 84.0006 27.7525 84.0602 27.643C84.1248 27.5237 84.185 27.4019 84.2466 27.2806C84.3028 27.1712 84.361 27.0632 84.4147 26.9522C84.4749 26.828 84.5291 26.7008 84.5863 26.575C84.6366 26.4641 84.6894 26.3541 84.7367 26.2417C84.791 26.1135 84.8398 25.9824 84.8911 25.8527C84.9354 25.7398 84.9828 25.6284 85.0247 25.514C85.0735 25.3813 85.1164 25.2457 85.1618 25.1111C85.2002 24.9967 85.2416 24.8843 85.2776 24.7689C85.3205 24.6314 85.3575 24.4913 85.3965 24.3523C85.429 24.2374 85.4645 24.124 85.4941 24.0081C85.5311 23.8656 85.5612 23.7212 85.5942 23.5772C85.6203 23.4618 85.6499 23.3484 85.6736 23.232C85.7042 23.0841 85.7278 22.9342 85.754 22.7848C85.7742 22.6704 85.7973 22.5575 85.8151 22.4427C85.8393 22.2854 85.8565 22.1261 85.8757 21.9678C85.8891 21.8584 85.9063 21.7504 85.9172 21.6399C85.9354 21.4619 85.9463 21.2815 85.9581 21.1015C85.9645 21.0093 85.9744 20.9181 85.9793 20.8254C85.9926 20.5665 85.9985 20.3057 85.999 20.0434C85.999 20.0291 86 20.0148 86 20C86.001 11.9152 80.0026 5.23464 72.2139 4.1563ZM79.3404 17.9528L70.0503 27.2431C69.4404 27.8526 68.6416 28.1573 67.8423 28.1573C67.043 28.1573 66.2442 27.8526 65.6343 27.2431L60.6605 22.2691C59.4412 21.0497 59.4412 19.073 60.6605 17.8537C61.8799 16.6348 63.8567 16.6348 65.0761 17.8537L67.8428 20.6203L74.9254 13.5374C76.1448 12.3185 78.1215 12.3185 79.3409 13.5374C80.5598 14.7572 80.5598 16.7334 79.3404 17.9528Z" fill="#00B894"/></svg>
          </a>
        </div>
      </div>
    </div>
    <div className="main">
      <div className="topbar">
        <div className="page-heading">
          <div className="eyebrow">پنل دراژه‌یار</div>
          <h1>${activePage.label}</h1>
        </div>
        <div className="userbox">
          ${!me.is_guest && html`<span className="role-chip">${me.role === "senior" ? "مدیر ارشد" : "مدیر بررسی‌کننده"}</span>`}
          <span>${me.display_name}</span>
          ${me.is_guest ? html`<span className="role-chip">دسترسی محلی مهمان</span>` : html`<button className="btn ghost sm" onClick=${doLogout}>خروج</button>`}
          ${localPanel && me.role === "senior" && html`<button type="button" className="app-exit-icon"
            aria-label="خروج از برنامه" title="خروج از برنامه" disabled=${!!exitState} onClick=${() => setExitState("confirm")}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M12 3v9m5.7-6.7a8 8 0 1 1-11.4 0" />
            </svg>
          </button>`}
          ${me.role === "senior" && html`<button type="button" className="app-update-icon"
            aria-label="بروزرسانی برنامه" title="بروزرسانی برنامه" onClick=${() => { setSettingsFocus("update:" + Date.now()); setPage("settings"); }}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M20 11a8.1 8.1 0 0 0-14.7-4L3 10" /><path d="M3 4v6h6" />
              <path d="M4 13a8.1 8.1 0 0 0 14.7 4L21 14" /><path d="M21 20v-6h-6" />
            </svg>
          </button>`}
        </div>
      </div>
      ${content}
      ${exitState && html`<${Modal} title="خروج از برنامه" onClose=${() => {
        if (exitState === "confirm") setExitState("");
      }}>
        ${exitState === "done"
          ? html`<p role="status">برنامه در حال بسته شدن است. اگر این زبانه باز ماند، آن را ببندید.</p>`
          : html`<p>پنجرهٔ پنل و برنامهٔ پایتون بسته می‌شوند و ربات بله متوقف می‌شود. ادامه می‌دهید؟</p>
            <div className="foot">
              <button type="button" className="btn red" disabled=${exitState === "pending"} onClick=${exitApp}>
                ${exitState === "pending" ? "در حال خروج…" : "تأیید خروج"}
              </button>
              <button type="button" className="btn ghost" disabled=${exitState === "pending"}
                onClick=${() => setExitState("")}>انصراف</button>
            </div>`}
      <//>`}
      <footer className="main-footer">
        <div className="footer-brand">
          <${AppIcon} className="footer-mark" />
          <div><strong>پنل مدیریت مشتریان</strong><span>سامانهٔ مدیریت مشتریان و فروشندگان</span></div>
        </div>
        <div className="footer-meta"><span>نسخه ${faDigits(version)}</span><span className="footer-divider"></span><span>محیط مدیریتی</span></div>
      </footer>
    </div>
    ${toast.node}
  </div>`;
}

ReactDOM.createRoot(document.getElementById("root")).render(html`<${App} />`);
