"""A Central do Nin Hub Overlay: janela grande aberta pela tecla Insert, com abas (Busca, Mapa, Timers, Registro, Lojas, Configurações).
Só lê a tela do jogo; aqui é tudo interface. Os dados vêm do site (atlas.py) e a lógica dos timers é a do Overlay."""
import threading
import time
import tkinter as tk
import webbrowser

from bosstimer import atlas, core
from bosstimer.roundui import KEY, RBtn, RFrame, Scroller, fit_all

W, H = 1000, 680
BG0, PANEL, CARD, LINE = "#0c0b0a", "#100e0b", "#17140f", "#2e2519"
ORANGE, GOLD_LT, MUT, TXT = "#e8913c", "#ffd58a", "#b0a48f", "#f3f1ee"
OK, WARN, BAD = "#5fd39a", "#ffc872", "#ff8a8e"
SEL = "#241a10"       # linha selecionada da lista
OUT = "#3a2f20"       # contorno de botão em repouso
TABS = [("busca", "Busca"), ("mapa", "Mapa"), ("bosses", "Timers"), ("registro", "Registro"), ("lojas", "Lojas"), ("config", "Configurações")]
CHIPS = [("all", "Tudo", None), ("mob", "Monstros", {"mob"}), ("item", "Itens", {"item"}), ("ore", "Minérios", {"ore"}), ("map", "Mapas", {"map"}), ("shop", "Lojas de jogadores", {"shop"})]
SITE = "https://nin-trade.pages.dev"
PLACEHOLDER = "Buscar monstro, item, minério, mapa ou loja…"


def _dedupe_sub(parts):
    out, seen = [], set()
    for p in parts:
        p = str(p).strip()
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p.capitalize() if p.isupper() else p)
    return " · ".join(out)


class Central:
    def __init__(self, root, cfg, title_fn, overlay, dock):
        self.root, self.cfg, self.title_fn, self.overlay, self.dock = root, cfg, title_fn, overlay, dock
        self.visible = False
        self._tip_hides = []
        self.rows = {}
        self.tab = "busca"
        self._keep = []
        self._res_imgs = []
        self._chip = "all"
        self._sel = None
        self._items = []
        self._cursor = -1
        self._togs = []
        self._dx = self._dy = 0
        self._recent_t = 0
        w = self.win = tk.Toplevel(root)
        w.overrideredirect(True)
        w.attributes("-topmost", True, "-alpha", float(cfg.get("central_alpha", 0.96)), "-transparentcolor", KEY)
        w.configure(bg=KEY)
        w.withdraw()
        self.shell = RFrame(w, fill=BG0, outline=ORANGE, radius=20, bg=KEY, fixed=(W, H))
        self.shell.pack()
        s = self.shell.inner
        self._build_header(s)
        self._build_footer(s)
        body = self.body = tk.Frame(s, bg=BG0)
        body.pack(fill="both", expand=True)
        self.pages = {n: tk.Frame(body, bg=BG0) for n, _ in TABS}
        self._build_busca(self.pages["busca"])
        self._build_mapa(self.pages["mapa"])
        self._build_bosses(self.pages["bosses"])
        self._build_registro(self.pages["registro"])
        self._build_lojas(self.pages["lojas"])
        w.bind("<Escape>", self._esc)
        for i, (n, _) in enumerate(TABS[:5], 1):
            w.bind(f"<Control-Key-{i}>", lambda e, n=n: self.show(n))
        w.bind("<Control-f>", lambda e: (self.show("busca"), self.entry.focus_set(), "break")[-1])
        self.show("busca")

    # ---------- utilidades ----------
    def _tip(self, w, text):
        """Dica ao parar o mouse sobre o botão: caixa escura com fio laranja, sempre dentro da tela; some ao sair, ao clicar ou ao fechar a Central."""
        st = {}

        def hide(_e=None):
            if st.get("job"):
                self.win.after_cancel(st["job"])
                st["job"] = None
            if st.get("w") is not None:
                try:
                    st["w"].destroy()
                except tk.TclError:
                    pass
                st["w"] = None

        def show():
            st["job"] = None
            if st.get("w") is not None or not self.visible:
                return
            t = tk.Toplevel(self.win)
            t.overrideredirect(True)
            t.attributes("-topmost", True)
            t.configure(bg=ORANGE, padx=1, pady=1)
            tk.Label(t, text=text, bg="#1d1912", fg=TXT, font=("Segoe UI", 9), padx=10, pady=5, justify="left").pack()
            t.update_idletasks()
            sw, sh = t.winfo_screenwidth(), t.winfo_screenheight()
            x = min(max(4, w.winfo_rootx()), sw - t.winfo_reqwidth() - 4)
            y = w.winfo_rooty() + w.winfo_height() + 6
            if y + t.winfo_reqheight() > sh - 4:
                y = w.winfo_rooty() - t.winfo_reqheight() - 6
            t.geometry(f"+{x}+{y}")
            st["w"] = t

        def enter(_e):
            hide()
            st["job"] = self.win.after(450, show)
        self._tip_hides.append(hide)
        for x in (w, getattr(w, "inner", None), getattr(w, "lab", None)):
            if x is not None:
                x.bind("<Enter>", enter, add="+")
                x.bind("<Leave>", hide, add="+")
                x.bind("<Button-1>", hide, add="+")

    def _btn(self, parent, text, cmd, primary=False, danger=False, **kw):
        """Botão padrão: primário (laranja cheio) só para a ação principal da tela."""
        if primary:
            return RBtn(parent, text, cmd, fg="#1a1008", normal=ORANGE, hot="#ffb060", outline=ORANGE, radius=12, padx=14, pady=5, font=("Segoe UI", 10, "bold"), **kw)
        return RBtn(parent, text, cmd, fg=BAD if danger else TXT, normal=CARD, hot="#2a2014", outline="#8a4a4a" if danger else OUT, radius=11, padx=12, pady=5,
                    font=("Segoe UI", 10), **kw)

    def _toggle_row(self, parent, label, hint, get, setter, bg=PANEL, wrap=420):
        """Linha 'rótulo + explicação + chave Ligado/Desligado'. A chave é repintada a cada tick (o estado pode mudar por outro caminho)."""
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", pady=7)
        col = tk.Frame(row, bg=bg)
        col.pack(side="left", fill="x", expand=True)
        tk.Label(col, text=label, bg=bg, fg=TXT, font=("Segoe UI", 11), anchor="w").pack(fill="x")
        if hint:
            tk.Label(col, text=hint, bg=bg, fg=MUT, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=wrap).pack(fill="x")
        pill = RFrame(row, fill=CARD, outline=LINE, radius=14, padx=14, pady=4, autowidth=True)
        pill.pack(side="right", padx=(10, 0))
        lab = tk.Label(pill.inner, text="", font=("Segoe UI", 10, "bold"), cursor="hand2", bg=CARD, width=9)
        lab.pack()

        def paint():
            on = bool(get())
            pill.recolor(fill="#3a2412" if on else CARD, outline=ORANGE if on else LINE)
            lab.config(text="Ligado" if on else "Desligado", fg=GOLD_LT if on else MUT)

        def click(_):
            setter(not get())
            paint()
        for w in (pill, pill.inner, lab):
            w.bind("<Button-1>", click)
        paint()
        self._togs.append(paint)
        return row

    def _slider(self, parent, label, key, lo, hi, default, apply, scale=100, bg=PANEL):
        tk.Label(parent, text=label, bg=bg, fg=MUT, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(12, 4))
        line = tk.Frame(parent, bg=bg)
        line.pack(fill="x")
        val = tk.Label(line, text="", bg=bg, fg=GOLD_LT, font=("Segoe UI", 10, "bold"), width=5, anchor="e")
        val.pack(side="right")
        cur = float(self.cfg.get(key, default)) * scale
        sc = tk.Scale(line, from_=lo, to=hi, orient="horizontal", showvalue=False, bg="#e8b04a", troughcolor="#1d1912", bd=0, relief="flat",
                      highlightthickness=0, activebackground=GOLD_LT, sliderrelief="flat", sliderlength=22, width=14)
        sc.set(cur)
        val.config(text=f"{cur:.0f}%")

        def changed(v):
            val.config(text=f"{float(v):.0f}%")
            self.cfg[key] = float(v) / scale
            apply()
            self.dock._save_cfg_later()
        sc.config(command=changed)
        sc.pack(side="left", fill="x", expand=True)

    def _paint_tree(self, w, bg):
        """Pinta uma linha da lista (e o que tem dentro), menos o quadro do ícone."""
        if isinstance(w, RFrame):
            return
        try:
            w.configure(bg=bg)
        except tk.TclError:
            pass
        for c in w.winfo_children():
            self._paint_tree(c, bg)

    # ---------- cabeçalho / rodapé ----------
    def _face_icon(self, size):
        """Ícone do programa (data/icone.png) como imagem do tk; None se o arquivo não existir."""
        try:
            from PIL import Image
            from bosstimer.dock import tk_image
            return tk_image(Image.open(core.ROOT / "data" / "icone.png").convert("RGBA").resize((size, size), Image.LANCZOS))
        except Exception:
            return None

    def _build_header(self, s):
        hd = self.header = tk.Frame(s, bg="#1a120a")
        hd.pack(fill="x")
        for w in (hd,):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag)
            w.bind("<ButtonRelease-1>", self._drag_end)
        logo = tk.Canvas(hd, width=40, height=40, bg="#1a120a", highlightthickness=0)
        logo.pack(side="left", padx=(12, 8), pady=10)
        self._logo_img = self._face_icon(40)
        pts = [20, 4, 24, 15, 36, 20, 24, 25, 20, 36, 16, 25, 4, 20, 16, 15]
        if self._logo_img is not None:
            logo.create_image(20, 20, image=self._logo_img)
        else:   # sem data/icone.png: a estrela antiga
            logo.create_polygon(pts, fill="#e8b04a", outline="")
            logo.create_oval(16, 16, 24, 24, fill="#1a120a", outline="")
        logo.bind("<ButtonPress-1>", self._drag_start)
        logo.bind("<B1-Motion>", self._drag)
        logo.bind("<ButtonRelease-1>", self._drag_end)
        self.tab_btns = {}
        for name, text in TABS[:5]:
            b = RBtn(hd, text, lambda n=name: self.show(n), fg=TXT, normal=CARD, hot="#2a2014", outline=OUT, radius=12, padx=15, pady=7, font=("Segoe UI", 10))
            b.pack(side="left", padx=3, pady=12)
            self.tab_btns[name] = b
        spacer = tk.Frame(hd, bg="#1a120a")
        spacer.pack(side="left", fill="x", expand=True)
        spacer.bind("<ButtonPress-1>", self._drag_start)
        spacer.bind("<B1-Motion>", self._drag)
        spacer.bind("<ButtonRelease-1>", self._drag_end)
        self.key_btn = RBtn(hd, "", self._key_menu, fg=GOLD_LT, normal=CARD, hot="#2a2014", outline="#6b4a1e", radius=12, padx=12, pady=6, font=("Segoe UI", 10))
        self.key_btn.pack(side="left", padx=(4, 6), pady=12)
        self._tip(self.key_btn, "Tecla que abre e fecha a Central (clique para mudar)")
        self._paint_key()
        self.tab_btns["config"] = RBtn(hd, "⚙", lambda: self.show("config"), fg="#cfc6b6", normal=CARD, hot="#2a2014", outline=OUT, icon=True, size=34,
                                       font=("Segoe UI Symbol", 13))
        self.tab_btns["config"].pack(side="left", padx=4, pady=10)
        self._tip(self.tab_btns["config"], "Configurações")
        mn = RBtn(hd, "—", self.minimize, fg="#cfc6b6", normal=CARD, hot="#2a2014", outline=OUT, icon=True, size=34, font=("Segoe UI Symbol", 12))
        mn.pack(side="left", padx=(4, 0), pady=10)
        self._tip(mn, "Esconder tudo na bandeja do relógio")
        cl = RBtn(hd, "✕", self.close, fg="#cfc6b6", normal=CARD, hot="#3a1a14", outline=OUT, icon=True, size=34, font=("Segoe UI Symbol", 12))
        cl.pack(side="left", padx=(4, 12), pady=10)
        self._tip(cl, "Fechar (Esc)")
        tk.Frame(s, bg="#3a2412", height=1).pack(fill="x")

    def _build_footer(self, s):
        tk.Frame(s, bg="#3a2412", height=1).pack(fill="x", side="bottom")
        ft = tk.Frame(s, bg=BG0)
        ft.pack(fill="x", side="bottom", padx=16, pady=7)
        tk.Label(ft, text="Dados: nin-trade.pages.dev", bg=BG0, fg=MUT, font=("Segoe UI", 9)).pack(side="left")
        for text, url in (("Site", SITE), ("GitHub", "https://github.com/Salilo/nin-hub-overlay")):
            RBtn(ft, text, lambda u=url: webbrowser.open(u), fg="#cfc6b6", normal=CARD, hot="#2a2014", outline=OUT, radius=10, padx=10, pady=4).pack(side="left", padx=(8, 0))
        self.acc_chip = RBtn(ft, "", lambda: (self.show("config"), self.dock._show_tab("acc")), fg=GOLD_LT, normal=CARD, hot="#2a2014", outline="#6b4a1e",
                             radius=10, padx=10, pady=4)
        self.acc_chip.pack(side="left", padx=(8, 0))
        RBtn(ft, "v2.1.0", lambda: webbrowser.open("https://github.com/Salilo/nin-hub-overlay/releases/latest"), fg="#cfc6b6", normal=CARD, hot="#2a2014", outline=OUT,
             radius=10, padx=10, pady=4).pack(side="right")
        side = RBtn(ft, "Encostar à direita", self._dock_right, fg="#cfc6b6", normal=CARD, hot="#2a2014", outline=OUT, radius=10, padx=10, pady=4)
        side.pack(side="right", padx=(0, 8))
        self._tip(side, "Move a Central para a lateral direita do jogo, longe do personagem")

    # ---------- aba Busca ----------
    def _build_busca(self, p):
        top = tk.Frame(p, bg=BG0)
        top.pack(fill="x", padx=18, pady=(14, 6))
        self.q = tk.StringVar()
        field = RFrame(top, fill="#14110d", outline=ORANGE, radius=14, padx=14, pady=6)
        field.pack(fill="x")
        self.entry = tk.Entry(field.inner, textvariable=self.q, bg="#14110d", fg=TXT, insertbackground=GOLD_LT, relief="flat", bd=0,
                              font=("Segoe UI", 14), highlightthickness=0)
        self.entry.pack(fill="x", ipady=5)
        self.ph = tk.Label(field.inner, text=PLACEHOLDER, bg="#14110d", fg=MUT, font=("Segoe UI", 13), cursor="xterm")
        self.ph.place(x=2, rely=0.5, anchor="w")
        self.ph.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.q.trace_add("write", lambda *a: self._on_query())
        self.entry.bind("<Return>", lambda e: self._open_cursor())
        self.entry.bind("<Down>", lambda e: self._move(1))
        self.entry.bind("<Up>", lambda e: self._move(-1))
        chips = tk.Frame(top, bg=BG0)
        chips.pack(fill="x", pady=(10, 0))
        self.chip_btns = {}
        for key, text, _ in CHIPS:
            b = RBtn(chips, text, lambda k=key: self._set_chip(k), fg=TXT, normal=CARD, hot="#2a2014", outline=OUT, radius=13, padx=14, pady=6)
            b.pack(side="left", padx=(0, 8))
            self.chip_btns[key] = b
        self._paint_chips()
        cols = tk.Frame(p, bg=BG0)
        cols.pack(fill="both", expand=True, padx=18, pady=(4, 10))
        left = RFrame(cols, fill=PANEL, outline=LINE, radius=14, padx=4, pady=4, fixed=(310, 400))
        left.pack(side="left", fill="y")
        self.count_lab = tk.Label(left.inner, text="", bg=PANEL, fg=ORANGE, font=("Segoe UI", 8, "bold"), anchor="w")
        self.count_lab.pack(fill="x", padx=8, pady=(6, 2))
        self.res_sc = Scroller(left.inner, PANEL)
        self.res_sc.pack(fill="both", expand=True, padx=(4, 2), pady=(0, 4))
        right = RFrame(cols, fill=PANEL, outline=LINE, radius=14, padx=6, pady=6)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.det_sc = Scroller(right.inner, PANEL)
        self.det_sc.pack(fill="both", expand=True, padx=(4, 2), pady=4)
        self._detail_hint()

    def _on_query(self):
        if self.q.get():
            self.ph.place_forget()
        else:
            self.ph.place(x=2, rely=0.5, anchor="w")
        self._search()

    def _detail_hint(self):
        for c in self.det_sc.inner.winfo_children():
            c.destroy()
        tk.Label(self.det_sc.inner, text="Escolha um resultado à esquerda para ver os detalhes.\nUse ↑ ↓ e Enter para andar pela lista.", bg=PANEL, fg=MUT,
                 font=("Segoe UI", 11), justify="left", anchor="w").pack(fill="x", padx=14, pady=20)
        self.det_sc.refresh(self._view_h())

    def _view_h(self):
        return H - 330

    def _set_chip(self, k):
        self._chip = k
        self._paint_chips()
        self._search()

    def _paint_chips(self):
        for k, b in self.chip_btns.items():
            on = k == self._chip
            b.normal = ORANGE if on else CARD
            b.recolor(fill=b.normal, outline=ORANGE if on else OUT)
            b.lab.config(fg="#1a1008" if on else TXT, font=("Segoe UI", 9, "bold" if on else "normal"))

    # --- lista de resultados com seleção por teclado ---
    def _reset_list(self):
        for c in self.res_sc.inner.winfo_children():
            c.destroy()
        self._items, self._cursor = [], -1

    def _add_item(self, row, pick):
        n = len(self._items)
        self._items.append({"row": row, "pick": pick})

        def click(e):
            self._set_cursor(n)
            pick()
        for w in self._walk(row):
            if not isinstance(w, RFrame) and not isinstance(w, tk.Canvas):
                w.bind("<Button-1>", click)
                try:
                    w.configure(cursor="hand2")
                except tk.TclError:
                    pass
            else:
                w.bind("<Button-1>", click)

    def _walk(self, w):
        yield w
        for c in w.winfo_children():
            yield from self._walk(c)

    def _set_cursor(self, i):
        if 0 <= self._cursor < len(self._items):
            self._paint_item(self._cursor, False)
        self._cursor = i
        if 0 <= i < len(self._items):
            self._paint_item(i, True)

    def _paint_item(self, i, on):
        row = self._items[i]["row"]
        try:
            self._paint_tree(row, SEL if on else PANEL)
            row.configure(highlightthickness=1 if on else 0, highlightbackground=ORANGE)
        except tk.TclError:
            pass

    def _move(self, d):
        if not self._items:
            return "break"
        i = min(len(self._items) - 1, max(0, self._cursor + d)) if self._cursor >= 0 else (0 if d > 0 else len(self._items) - 1)
        self._set_cursor(i)
        sc, row = self.res_sc, self._items[i]["row"]
        try:
            top = sc.cv.canvasy(0)
            y0, y1 = row.winfo_y(), row.winfo_y() + row.winfo_height()
            if y0 < top or y1 > top + sc.view_h:
                sc.cv.yview_moveto(max(0, y0 - 20) / max(1, sc.content_h))
                sc._draw_bar()
        except tk.TclError:
            pass
        self._items[i]["pick"]()
        return "break"

    def _open_cursor(self):
        if not self._items:
            return
        self._items[max(0, self._cursor)]["pick"]()

    def _esc(self, e=None):
        if self.tab == "busca" and self.q.get():
            self.q.set("")
            return "break"
        self.close()
        return "break"

    # --- busca no atlas ---
    def _search(self):
        self._reset_list()
        q = self.q.get().strip()
        at = self.dock.atlas
        if self._chip == "shop":
            if q:
                return self._search_shops(q)
            self.count_lab.config(text="DIGITE O NOME DO JOGADOR OU DA LOJA")
            self.res_sc.refresh(self._view_h())
            return
        if not q:
            return self._suggest()
        if not at.ready:
            self.count_lab.config(text="CARREGANDO DADOS DO SITE…")
            self.res_sc.refresh(self._view_h())
            return
        kinds = next(k for key, _, k in CHIPS if key == self._chip)
        res = [r for r in at.search(q, 60) if kinds is None or r["kind"] in kinds]
        seen, uniq = set(), []
        for r in res:
            k = (r["kind"], r["label"], r["sub"])
            if k not in seen:
                seen.add(k)
                uniq.append(r)
        self.count_lab.config(text=f"{len(uniq)} RESULTADOS" if uniq else "NADA ENCONTRADO")
        self._results = uniq
        self._render(uniq)

    def _subtitle(self, r):
        kind, sub = r["kind"], r["sub"]
        if kind == "mob":
            return _dedupe_sub(["Monstro"] + sub.replace("Mob nv", "nv", 1).split(" · "))
        if kind == "item":
            return _dedupe_sub(["Item"] + sub.split(" · "))
        if kind == "ore":
            return "Minério"
        return "Mapa"

    def _render(self, res):
        jobs = []
        for r in res:
            row = tk.Frame(self.res_sc.inner, bg=PANEL)
            row.pack(fill="x")
            fn = self._icon_fn(r)
            if fn:
                box = self.dock._icon_box(row, None, 38, None)
                box.pack(side="left", padx=(8, 0), pady=5)
                jobs.append((box, fn, r["label"]))
            else:
                tk.Frame(row, bg=PANEL, width=3).pack(side="left", fill="y")
            col = tk.Frame(row, bg=PANEL)
            col.pack(side="left", fill="x", expand=True, padx=8, pady=6)
            color = atlas.RARITY_COLOR.get(r["ref"].get("rarity") or "Common", TXT) if r["kind"] == "item" else TXT
            tk.Label(col, text=r["label"], bg=PANEL, fg=color, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
            tk.Label(col, text=self._subtitle(r), bg=PANEL, fg=MUT, font=("Segoe UI", 9), anchor="w").pack(fill="x")
            tk.Frame(self.res_sc.inner, bg="#1c1710", height=1).pack(fill="x")
            self._add_item(row, lambda rr=r: self._pick(rr))
        self.res_sc.refresh(self._view_h())
        self._load_icons(jobs)

    def _icon_fn(self, r):
        ref = r["ref"]
        if r["kind"] == "mob":
            return lambda: atlas.mob_image(ref["npc"], (28, 28))
        if r["kind"] == "item":
            return lambda: atlas.item_image(ref.get("game_item_id"), (28, 28))
        if r["kind"] == "ore":
            return lambda: atlas.item_image(atlas.ORE_ICON[ref], (28, 28))
        return None

    def _load_icons(self, jobs):
        """Baixa as imagens em segundo plano (a 1ª vez vem do site) e põe nos quadros quando chegam; sem imagem, a inicial do nome."""
        if not jobs:
            return
        token = self._icon_tok = object()
        self._res_imgs = []
        flag = {}

        def work():
            for _, fn, _l in jobs:
                try:
                    fn()
                except Exception:
                    pass
            flag["done"] = True
        threading.Thread(target=work, daemon=True).start()

        def done():
            if token is not self._icon_tok:
                return
            if not flag.get("done"):
                return self.root.after(150, done)
            from bosstimer.dock import tk_image
            for box, fn, name in jobs:
                try:
                    if not box.winfo_exists():
                        continue
                    ph = tk_image(fn())
                    if ph:
                        self._res_imgs.append(ph)
                        tk.Label(box.inner, image=ph, bg=box.fill, bd=0).pack(expand=True)
                    else:
                        tk.Label(box.inner, text=(name or "?")[:1].upper(), bg=box.fill, fg=MUT, font=("Segoe UI", 12, "bold"), bd=0).pack(expand=True)
                except Exception as e:
                    from bosstimer import app
                    app.log(f"icone erro: {e!r}")
        self.root.after(150, done)

    def _suggest(self):
        """Busca vazia: últimas buscas e alguns bosses/minérios, para já ter o que clicar."""
        at = self.dock.atlas
        if not at.ready:
            self.count_lab.config(text="CARREGANDO DADOS DO SITE…")
            self.res_sc.refresh(self._view_h())
            return
        res = []
        for n in self.cfg.get("recent_searches", [])[:5]:
            res += at.search(n, 1)
        seen = set()
        bosses = []
        for m in sorted((m for m in at.mobs if m["boss"] and "sealed" not in m["name"].lower()), key=lambda m: (-m["level"], m["name"])):
            if m["name"] not in seen:
                seen.add(m["name"])
                bosses.append(m)
        res += [{"kind": "mob", "label": m["name"], "sub": f"Mob nv {m['level']} · Boss", "ref": m} for m in bosses[:6]]
        res += [{"kind": "ore", "label": atlas.ORE_NAME[r], "sub": "Minério", "ref": r} for r in list(atlas.ORE_NAME)[:3]]
        seen_r = set()
        res = [r for r in res if not ((r["kind"], r["label"]) in seen_r or seen_r.add((r["kind"], r["label"])))]
        kinds = next(k for key, _, k in CHIPS if key == self._chip)
        if kinds:
            res = [r for r in res if r["kind"] in kinds]
        self.count_lab.config(text="BUSCAS RECENTES E SUGESTÕES")
        self._results = res
        self._render(res)

    def _remember(self, label):
        rec = [x for x in self.cfg.get("recent_searches", []) if x != label]
        self.cfg["recent_searches"] = [label] + rec[:7]
        self.dock._save_cfg_later()

    def _pick(self, r):
        self._sel = r
        self._remember(r["label"])
        for c in self.det_sc.inner.winfo_children():
            c.destroy()
        self._keep = []
        self.dock.show_card(r, container=self.det_sc.inner, keep=self._keep, on_close=self._detail_hint, wrap=520)
        fit_all(self.det_sc.inner)
        self.det_sc.refresh(self._view_h())

    # --- lojas de jogadores (site) ---
    def _rest(self, path):
        import json
        import urllib.request
        from bosstimer import room
        rq = urllib.request.Request(f"{room.URL}/rest/v1/{path}", headers={"apikey": room.KEY})
        return json.loads(urllib.request.urlopen(rq, timeout=12).read().decode("utf-8"))

    def _map_name(self, mid):
        from bosstimer import shop
        return shop.ALLOWED_MAPS.get(mid) or self.dock.SHOP_MAP_NAMES.get(mid, f"mapa {mid}")

    def _fetch(self, path, done):
        """Consulta o site em segundo plano; `done(rows|None)` roda na thread do tk."""
        out = {}

        def work():
            try:
                out["rows"] = self._rest(path)
            except Exception:
                out["rows"] = None
        threading.Thread(target=work, daemon=True).start()

        def poll():
            if "rows" not in out:
                return self.root.after(200, poll)
            done(out["rows"])
        self.root.after(200, poll)

    def _shop_row(self, parent, r, pick, bg=PANEL):
        from bosstimer import shop as _s
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x")
        col = tk.Frame(row, bg=bg)
        col.pack(fill="x", padx=11, pady=6)
        tk.Label(col, text=r.get("owner_name") or r["name"], bg=bg, fg=TXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        old = _s.stale(r)
        tk.Label(col, text=f"{self._map_name(r['map_id'])} · {'Móvel' if r['kind'] == 'mobile' else 'Em casa'}" + ("  ·  ⚠ registrada há +24 h" if old else ""),
                 bg=bg, fg=BAD if old else MUT, font=("Segoe UI", 9), anchor="w").pack(fill="x")
        tk.Frame(parent, bg="#1c1710", height=1).pack(fill="x")
        if old:
            row.configure(highlightthickness=1, highlightbackground="#e5484d")
        return row

    def _retry_btn(self, parent, fn, text="Não foi possível falar com o site."):
        tk.Label(parent, text=text, bg=PANEL, fg=BAD, font=("Segoe UI", 10), anchor="w", wraplength=270).pack(fill="x", padx=11, pady=(10, 4))
        self._btn(parent, "Tentar de novo", fn).pack(anchor="w", padx=11)

    def _search_shops(self, q):
        from urllib.parse import quote
        self.count_lab.config(text="CONSULTANDO O SITE…")
        self.res_sc.refresh(self._view_h())
        token = self._tok = object()
        safe = "".join(ch for ch in q if ch.isalnum() or ch in " -_")
        pat = quote(f"*{safe}*")

        def done(rows):
            if token is not self._tok or self._chip != "shop":
                return
            self._reset_list()
            if rows is None:
                self.count_lab.config(text="SEM CONEXÃO COM O SITE")
                self._retry_btn(self.res_sc.inner, lambda: self._search_shops(q))
                self.res_sc.refresh(self._view_h())
                return
            from bosstimer import shop as _s
            rows = [r for r in rows if not _s.expired(r)][:30]
            self.count_lab.config(text=f"{len(rows)} LOJAS" if rows else "NENHUMA LOJA")
            self._results = [{"kind": "shop", "ref": r, "label": r.get("owner_name") or r["name"]} for r in rows]
            for r in rows:
                self._add_item(self._shop_row(self.res_sc.inner, r, None), lambda rr=r: self._pick_shop(rr))
            self.res_sc.refresh(self._view_h())
        self._fetch(f"shops?or=(owner_name.ilike.{pat},name.ilike.{pat})&open=eq.true&select=id,name,owner_name,kind,map_id,updated_at,created_at&limit=40", done)

    def _pick_shop(self, r):
        from bosstimer import shop as _s
        for c in self.det_sc.inner.winfo_children():
            c.destroy()
        box = self.det_sc.inner
        tk.Label(box, text=r.get("owner_name") or r["name"], bg=PANEL, fg=GOLD_LT, font=("Segoe UI", 15, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 0))
        tk.Label(box, text=f"{self._map_name(r['map_id'])} · {'Loja móvel' if r['kind'] == 'mobile' else 'Loja em casa'}", bg=PANEL, fg=MUT,
                 font=("Segoe UI", 10), anchor="w").pack(fill="x", padx=14)
        if _s.stale(r):
            tk.Label(box, text="⚠ Loja registrada há mais de 24 horas. Os preços podem estar desatualizados.", bg="#2a1214", fg=BAD, font=("Segoe UI", 10, "bold"),
                     anchor="w", justify="left", wraplength=520).pack(fill="x", padx=14, pady=(8, 0))
        wait = tk.Label(box, text="Carregando itens…", bg=PANEL, fg=MUT, font=("Segoe UI", 10), anchor="w")
        wait.pack(fill="x", padx=14, pady=10)
        self.det_sc.refresh(self._view_h())

        def done(rows):
            if not wait.winfo_exists():
                return
            if rows is None:
                wait.destroy()
                self._retry_btn(box, lambda: self._pick_shop(r))
            else:
                wait.config(text="ITENS À VENDA" if rows else "Loja sem itens.", fg=ORANGE if rows else MUT, font=("Segoe UI", 8, "bold") if rows else ("Segoe UI", 10))
                for it in rows:
                    line = tk.Frame(box, bg=PANEL)
                    line.pack(fill="x", padx=14, pady=3)
                    tk.Label(line, text=f"{it['item_name']}  ×{it['quantity']}", bg=PANEL, fg=TXT, font=("Segoe UI", 10), anchor="w").pack(side="left")
                    tk.Label(line, text=f"{it['price']:,} ryo".replace(",", "."), bg=PANEL, fg=GOLD_LT, font=("Segoe UI", 10, "bold")).pack(side="right")
                    tk.Frame(box, bg="#1c1710", height=1).pack(fill="x", padx=14)
            self.det_sc.refresh(self._view_h())
        self._fetch(f"shop_items?shop_id=eq.{r['id']}&select=item_name,quantity,price&order=item_name.asc&limit=80", done)

    # ---------- aba Mapa ----------
    def _build_mapa(self, p):
        cols = tk.Frame(p, bg=BG0)
        cols.pack(fill="both", expand=True, padx=18, pady=14)
        left = tk.Frame(cols, bg=BG0)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="Mapa-múndi", bg=BG0, fg=TXT, font=("Segoe UI", 18, "bold"), anchor="w").pack(fill="x")
        tk.Label(left, text="Abra o mapa-múndi no jogo e o overlay aparece junto: minérios, monstros, peixes e busca.", bg=BG0, fg=MUT,
                 font=("Segoe UI", 10), anchor="w").pack(fill="x", pady=(2, 12))
        self.map_status = tk.Label(left, text="", bg=BG0, fg=GOLD_LT, font=("Segoe UI", 11, "bold"), anchor="w")
        self.map_status.pack(fill="x", pady=(0, 12))
        card = RFrame(left, fill=PANEL, outline=LINE, radius=14, padx=16, pady=8)
        card.pack(fill="x")

        def setter(var, key):
            def f(v):
                var.set(bool(v))
                self.cfg[key] = bool(v)
                self.dock._save_cfg()
            return f
        self._toggle_row(card.inner, "Mostrar minérios no mapa", "Ícones sobre cada depósito de minério.", lambda: self.dock.show_ores.get(),
                         setter(self.dock.show_ores, "layer_ores"))
        tk.Frame(card.inner, bg="#1c1710", height=1).pack(fill="x")
        self._toggle_row(card.inner, "Mostrar monstros no mapa", "Selo com a foto e a quantidade que nasce em cada ponto.", lambda: self.dock.show_mobs.get(),
                         setter(self.dock.show_mobs, "layer_mobs"))
        kc = RFrame(left, fill=PANEL, outline=LINE, radius=14, padx=16, pady=10)
        kc.pack(fill="x", pady=(12, 0))
        self.map_key_lab = tk.Label(kc.inner, text="", bg=PANEL, fg=TXT, font=("Segoe UI", 11), anchor="w")
        self.map_key_lab.pack(side="left")
        self._btn(kc.inner, "Mudar tecla…", lambda: (self.show("config"), self.dock._show_tab("map"))).pack(side="right")
        right = RFrame(cols, fill=PANEL, outline=LINE, radius=14, padx=16, pady=12, fixed=(380, 400))
        right.pack(side="left", fill="y", padx=(14, 0))
        r = right.inner
        tk.Label(r, text="VELOCIDADE DE ATUALIZAÇÃO", bg=PANEL, fg=MUT, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x")
        prow = tk.Frame(r, bg=PANEL)
        prow.pack(fill="x", pady=(6, 4))
        self.speed_btns = {}
        for key, text in (("fast", "Rápido"), ("normal", "Normal"), ("eco", "Econômico")):
            b = RBtn(prow, text, lambda k=key: self._set_speed(k), fg=TXT, normal=CARD, hot="#2a2014", outline=OUT, radius=12, padx=12, pady=5, font=("Segoe UI", 10))
            b.pack(side="left", padx=(0, 6))
            self.speed_btns[key] = b
        self.speed_desc = tk.Label(r, text="", bg=PANEL, fg=MUT, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=340)
        self.speed_desc.pack(fill="x")
        self._slider(r, "OPACIDADE DAS JANELAS", "dock_alpha", 50, 100, 0.9, self.dock._apply_alpha)
        self._slider(r, "TAMANHO DOS ÍCONES E MONSTROS", "oremap_icon_scale", 60, 160, 100, lambda: self.dock.oremap.reload_icons(), scale=1)
        self._set_speed(self.cfg.get("oremap_speed", "normal"), save=False)

    def _set_speed(self, key, save=True):
        if save:
            self.cfg["oremap_speed"] = key
            self.dock._save_cfg()
        for k, b in self.speed_btns.items():
            on = k == key
            b.normal = "#3a2412" if on else CARD
            b.recolor(fill=b.normal, outline=ORANGE if on else OUT)
            b.lab.config(fg=GOLD_LT if on else TXT, font=("Segoe UI", 10, "bold" if on else "normal"))
        self.speed_desc.config(text=self.dock.SPEED_TEXT.get(key, ""))

    # ---------- aba Timers ----------
    def _build_bosses(self, p):
        cols = tk.Frame(p, bg=BG0)
        cols.pack(fill="both", expand=True, padx=18, pady=14)
        left = tk.Frame(cols, bg=BG0)
        left.pack(side="left", fill="both", expand=True)
        head = tk.Frame(left, bg=BG0)
        head.pack(fill="x")
        tk.Label(head, text="Timers de respawn", bg=BG0, fg=TXT, font=("Segoe UI", 16, "bold")).pack(side="left")
        self._btn(head, "＋ Adicionar boss", self._add_boss, primary=True).pack(side="right")
        self.live_lab = tk.Label(left, text="", bg=BG0, fg=GOLD_LT, font=("Segoe UI", 10, "bold"), anchor="w")
        self.live_lab.pack(fill="x", pady=(10, 2))
        self.live_bar = tk.Frame(left, bg="#26221b", height=8)
        self.live_fill = tk.Frame(self.live_bar, bg=ORANGE, height=8)
        self.live_fill.place(x=0, y=0, relheight=1, relwidth=0)
        self.rows_sc = Scroller(left, BG0)
        self.rows_sc.pack(fill="both", expand=True, pady=(8, 0))
        self.rows_parent = self.rows_sc.inner
        self.empty_lab = tk.Frame(self.rows_parent, bg=BG0)
        tk.Label(self.empty_lab, text="⏱", bg=BG0, fg="#6b4a1e", font=("Segoe UI Symbol", 34)).pack(pady=(60, 6))
        tk.Label(self.empty_lab, text="Nenhum timer ainda", bg=BG0, fg=TXT, font=("Segoe UI", 14, "bold")).pack()
        tk.Label(self.empty_lab, text="Selecione um boss no jogo e o timer começa sozinho,\nou adicione um pela lista.", bg=BG0, fg=MUT, font=("Segoe UI", 10),
                 justify="center").pack(pady=(4, 12))
        self._btn(self.empty_lab, "＋ Adicionar boss", self._add_boss, primary=True).pack()
        right = RFrame(cols, fill=PANEL, outline=LINE, radius=14, padx=14, pady=10, fixed=(300, 400))
        right.pack(side="left", fill="y", padx=(14, 0))
        r = right.inner
        tk.Label(r, text="O QUE APARECE NA TELA", bg=PANEL, fg=ORANGE, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x")
        self._toggle_row(r, "Radar de vida", "Barra de vida do boss selecionado no jogo.", lambda: self.cfg.get("show_live", True), self._set_radar, wrap=140)
        self._toggle_row(r, "Lista flutuante", "A lista pequena de timers sobre o jogo.", lambda: not self.overlay.hidden, self._set_mini, wrap=140)
        tk.Label(r, text="ATALHOS", bg=PANEL, fg=ORANGE, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(8, 4))
        for a, b in (("Drops de um boss", f"{self.cfg.get('drops_key', 'shift').title()} + mouse"), ("Info de um item", f"{self.cfg.get('item_key', 'shift').title()} + mouse"),
                     ("Mapa-múndi", "[")):
            line = tk.Frame(r, bg=PANEL)
            line.pack(fill="x", pady=1)
            tk.Label(line, text=a, bg=PANEL, fg="#cfc6b6", font=("Segoe UI", 9)).pack(side="left")
            tk.Label(line, text=b, bg=PANEL, fg=GOLD_LT, font=("Consolas", 10, "bold")).pack(side="right")

    def _set_radar(self, v):
        self.cfg["show_live"] = bool(v)
        self.overlay.apply_settings()

    def _set_mini(self, v):
        if bool(v) == self.overlay.hidden:
            self.overlay.toggle_window()

    def _add_boss(self):
        self.overlay.show_window()
        self.overlay.toggle("list")

    def rebuild_rows(self, snap):
        for w in self.rows_parent.winfo_children():
            if w is not self.empty_lab:
                w.destroy()
        self.rows = self.overlay._make_rows(self.rows_parent, snap) if snap else {}
        if snap:
            self.empty_lab.pack_forget()
        else:
            self.empty_lab.pack(fill="x", padx=10, pady=0)
        if self.visible:
            fit_all(self.rows_parent)
            self.rows_sc.refresh(self._view_h() + 90)

    # ---------- aba Registro ----------
    def _build_registro(self, p):
        cols = tk.Frame(p, bg=BG0)
        cols.pack(fill="both", expand=True, padx=18, pady=14)
        left = tk.Frame(cols, bg=BG0)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="Registro de bosses", bg=BG0, fg=TXT, font=("Segoe UI", 16, "bold"), anchor="w").pack(fill="x")
        tk.Label(left, text="O que o programa viu: avistados, mortes e nascimentos, seus ou do grupo.", bg=BG0, fg=MUT, font=("Segoe UI", 10), anchor="w").pack(fill="x", pady=(2, 8))
        chips = tk.Frame(left, bg=BG0)
        chips.pack(fill="x")
        self._rfilter = "all"
        self.rchips = {}
        for key, text in (("all", "Tudo"), ("mine", "Meus"), ("group", "Do grupo")):
            b = RBtn(chips, text, lambda k=key: self._set_rfilter(k), fg=TXT, normal=CARD, hot="#2a2014", outline=OUT, radius=13, padx=14, pady=6)
            b.pack(side="left", padx=(0, 8))
            self.rchips[key] = b
        self.reg_sc = Scroller(left, BG0)
        self.reg_sc.pack(fill="both", expand=True, pady=(10, 0))
        self._reg_n = -1
        right = RFrame(cols, fill=PANEL, outline=LINE, radius=14, padx=14, pady=10, fixed=(300, 400))
        right.pack(side="left", fill="y", padx=(14, 0))
        r = right.inner
        tk.Label(r, text="GRUPO PRIVADO", bg=PANEL, fg=ORANGE, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x")
        self.group_state = tk.Label(r, text="", bg=PANEL, fg=TXT, font=("Segoe UI", 10, "bold"), anchor="w", justify="left", wraplength=260)
        self.group_state.pack(fill="x", pady=(6, 6))
        self.grp_box = tk.Frame(r, bg=PANEL)
        self.grp_box.pack(fill="x")
        self._grp_code = object()
        self._paint_rchips()

    def _paint_group(self, code):
        """Sem grupo: só criar/entrar. Com grupo: copiar código/link e sair."""
        if code == self._grp_code:
            return
        self._grp_code = code
        for c in self.grp_box.winfo_children():
            c.destroy()
        o = self.overlay
        acts = ([("Copiar código", o.copy_code, False), ("Copiar link", o.copy_link, False), ("Sair do grupo", o.leave_group, True)] if code
                else [("Criar grupo", o.create_group, False), ("Entrar com código ou link", o.ask_room, False)])
        for text, fn, bad in acts:
            self._btn(self.grp_box, text, fn, danger=bad).pack(fill="x", pady=3)
        self.group_state.config(text=(f"● Conectado · código {code}" if code else "Sem grupo. Crie um ou entre com um código."), fg=OK if code else TXT)

    def _set_rfilter(self, k):
        self._rfilter = k
        self._paint_rchips()
        self._reg_n = -1

    def _paint_rchips(self):
        for k, b in self.rchips.items():
            on = k == self._rfilter
            b.normal = ORANGE if on else CARD
            b.recolor(fill=b.normal, outline=ORANGE if on else OUT)
            b.lab.config(fg="#1a1008" if on else TXT, font=("Segoe UI", 9, "bold" if on else "normal"))

    def _render_registro(self):
        ev = [e for e in reversed(self.overlay.events) if self._rfilter == "all" or (e["mine"] == (self._rfilter == "mine"))]
        for c in self.reg_sc.inner.winfo_children():
            c.destroy()
        if not ev:
            tk.Label(self.reg_sc.inner, text="Nada registrado ainda. Quando um boss for avistado, morrer ou nascer, aparece aqui.", bg=BG0, fg=MUT,
                     font=("Segoe UI", 10), anchor="w", justify="left", wraplength=560).pack(fill="x", padx=6, pady=16)
        look = {"morreu": ("✕ morreu", BAD), "nasceu": ("● nasceu", OK), "avistado": ("◉ avistado", ORANGE)}
        for e in ev[:120]:
            row = tk.Frame(self.reg_sc.inner, bg=BG0)
            row.pack(fill="x", padx=6)
            tk.Label(row, text=time.strftime("%d/%m %H:%M", time.localtime(e["t"])), bg=BG0, fg=MUT, font=("Consolas", 10), width=12, anchor="w").pack(side="left", pady=8)
            tk.Label(row, text=e["name"], bg=BG0, fg=TXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(side="left")
            if e["map"]:
                tk.Label(row, text="  · " + e["map"], bg=BG0, fg=MUT, font=("Segoe UI", 9), anchor="w").pack(side="left")
            tk.Label(row, text="você" if e["mine"] else "grupo", bg=BG0, fg=MUT, font=("Segoe UI", 9), width=7, anchor="e").pack(side="right")
            txt, col = look.get(e["kind"], (e["kind"], TXT))
            tk.Label(row, text=txt, bg=BG0, fg=col, font=("Segoe UI", 10, "bold"), width=11, anchor="e").pack(side="right")
            tk.Frame(self.reg_sc.inner, bg="#1c1710", height=1).pack(fill="x")
        self.reg_sc.refresh(self._view_h() + 90)

    # ---------- aba Lojas ----------
    def _build_lojas(self, p):
        cols = tk.Frame(p, bg=BG0)
        cols.pack(fill="both", expand=True, padx=18, pady=14)
        left = tk.Frame(cols, bg=BG0)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="Lojas", bg=BG0, fg=TXT, font=("Segoe UI", 18, "bold"), anchor="w").pack(fill="x")
        tk.Label(left, text="Registre lojas do jogo no site e veja o que os outros jogadores vendem.", bg=BG0, fg=MUT, font=("Segoe UI", 10), anchor="w").pack(fill="x", pady=(2, 12))
        card = RFrame(left, fill=PANEL, outline=LINE, radius=14, padx=16, pady=8)
        card.pack(fill="x")
        self._toggle_row(card.inner, "Ler lojas do jogo", "Quando você abre uma loja no jogo, o overlay lê itens e preços e oferece registrar no site. Desligado: nada é lido nem enviado.",
                         lambda: self._reading_on(), self._set_reading)
        self.shop_state = tk.Label(left, text="", bg=BG0, fg=GOLD_LT, font=("Segoe UI", 10, "bold"), anchor="w", justify="left", wraplength=520)
        self.shop_state.pack(fill="x", pady=(10, 0))
        row = tk.Frame(left, bg=BG0)
        row.pack(fill="x", pady=14)
        self._btn(row, "Ver lojas no site", lambda: webbrowser.open(SITE + "/#/lojas"), primary=True).pack(side="left")
        self._btn(row, "Minha loja", lambda: webbrowser.open(SITE + "/#/lojas/minha")).pack(side="left", padx=8)
        self._btn(row, "Conta…", lambda: (self.show("config"), self.dock._show_tab("acc"))).pack(side="left")
        right = RFrame(cols, fill=PANEL, outline=LINE, radius=14, padx=6, pady=8, fixed=(380, 400))
        right.pack(side="left", fill="y", padx=(14, 0))
        tk.Label(right.inner, text="LOJAS RECENTES NO SITE", bg=PANEL, fg=ORANGE, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", padx=8, pady=(2, 4))
        self.recent_sc = Scroller(right.inner, PANEL)
        self.recent_sc.pack(fill="both", expand=True, padx=(4, 2))

    def _reading_on(self):
        from bosstimer import shop
        return shop.reading_on(self.cfg)

    def _set_reading(self, v):
        self.cfg["shop_reading"] = bool(v)
        self.dock._save_cfg()
        self.dock.refresh_account()
        o = self.overlay
        o.shop_set(o.shop_mode, "")

    def _load_recent(self):
        if time.time() - self._recent_t < 60:
            return
        self._recent_t = time.time()
        inner = self.recent_sc.inner
        for c in inner.winfo_children():
            c.destroy()
        tk.Label(inner, text="Consultando o site…", bg=PANEL, fg=MUT, font=("Segoe UI", 10)).pack(anchor="w", padx=8, pady=8)

        def done(rows):
            for c in inner.winfo_children():
                c.destroy()
            if rows is None:
                self._recent_t = 0
                self._retry_btn(inner, lambda: (setattr(self, "_recent_t", 0), self._load_recent()))
            else:
                from bosstimer import shop as _s
                rows = [r for r in rows if not _s.expired(r)][:12]
                if not rows:
                    tk.Label(inner, text="Nenhuma loja aberta agora.", bg=PANEL, fg=MUT, font=("Segoe UI", 10)).pack(anchor="w", padx=8, pady=8)
                ctl = {}
                for r in rows:
                    ctl[r["id"]] = self._recent_row(inner, r)
                if rows:
                    ids = ",".join(r["id"] for r in rows)
                    self._fetch(f"shop_items?shop_id=in.({ids})&select=shop_id,game_item_id,item_name,quantity,price&order=price.desc&limit=500",
                                lambda its, c=ctl: self._recent_items(c, its))
            self.recent_sc.refresh(330)
        self._fetch("shops?open=eq.true&order=updated_at.desc&select=id,name,owner_name,kind,map_id,x,y,updated_at,created_at&limit=30", done)

    def _recent_row(self, parent, r):
        """Uma loja da lista 'recentes': nome e mapa, ícones do que vende e um + que abre os itens e o ponto no mapa."""
        from bosstimer import shop as _s
        bg = PANEL
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x")
        top = tk.Frame(row, bg=bg)
        top.pack(fill="x", padx=11, pady=(6, 2))
        col = tk.Frame(top, bg=bg)
        col.pack(side="left", fill="x", expand=True)
        old = _s.stale(r)
        tk.Label(col, text=r.get("owner_name") or r["name"], bg=bg, fg=TXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        tk.Label(col, text=f"{self._map_name(r['map_id'])} · {'Móvel' if r['kind'] == 'mobile' else 'Em casa'}" + ("  ·  ⚠ +24 h" if old else ""),
                 bg=bg, fg=BAD if old else MUT, font=("Segoe UI", 9), anchor="w").pack(fill="x")
        for w in (col, *col.winfo_children()):
            w.bind("<Button-1>", lambda e, rr=r: self._open_shop(rr))
            w.configure(cursor="hand2")
        st = {"open": False, "items": None, "imgs": []}
        strip = tk.Frame(row, bg=bg)
        strip.pack(fill="x", padx=11)
        tk.Label(strip, text="Carregando itens…", bg=bg, fg=MUT, font=("Segoe UI", 9)).pack(anchor="w")
        detail = tk.Frame(row, bg="#0d0b08")
        tk.Frame(parent, bg="#1c1710", height=1).pack(fill="x")

        def toggle():
            st["open"] = not st["open"]
            btn.lab.config(text="–" if st["open"] else "+")
            if st["open"]:
                detail.pack(fill="x", padx=11, pady=(6, 6))
                self._fill_detail(detail, r, st)
            else:
                detail.pack_forget()
            self.recent_sc.refresh(330)
        btn = RBtn(top, "+", toggle, fg=GOLD_LT, normal=CARD, hot="#2a2014", outline=OUT, icon=True, size=28, font=("Segoe UI", 12, "bold"))
        btn.pack(side="right", padx=(6, 0))
        self._tip(btn, "Ver o que a loja vende e onde fica")
        if old:
            row.configure(highlightthickness=1, highlightbackground="#e5484d")
        return {"strip": strip, "detail": detail, "st": st, "bg": bg, "row": r}

    def _recent_items(self, ctl, items):
        """Chegaram os itens de todas as lojas: ícones na linha de cada uma (as imagens vêm do site em segundo plano)."""
        by = {}
        for it in items or []:
            by.setdefault(it["shop_id"], []).append(it)
        jobs = []
        for sid, c in ctl.items():
            if not c["strip"].winfo_exists():
                continue
            lst = by.get(sid, []) if items is not None else None
            c["st"]["items"] = lst
            for w in c["strip"].winfo_children():
                w.destroy()
            if lst is None:
                tk.Label(c["strip"], text="Sem conexão para ler os itens.", bg=c["bg"], fg=MUT, font=("Segoe UI", 9)).pack(anchor="w")
            elif not lst:
                tk.Label(c["strip"], text="Sem itens registrados.", bg=c["bg"], fg=MUT, font=("Segoe UI", 9)).pack(anchor="w")
            else:
                for it in lst[:7]:
                    jobs.append((c, it))
                if len(lst) > 7:
                    tk.Label(c["strip"], text=f"+{len(lst) - 7}", bg=c["bg"], fg=MUT, font=("Segoe UI", 9, "bold")).pack(side="right")
        self._load_strip_icons(jobs)

    def _load_strip_icons(self, jobs):
        if not jobs:
            return
        flag = {}

        def work():
            for _c, it in jobs:
                try:
                    atlas.item_image(it.get("game_item_id"), (24, 24))
                except Exception:
                    pass
            flag["done"] = True
        threading.Thread(target=work, daemon=True).start()

        def done():
            if not flag.get("done"):
                return self.root.after(150, done)
            from bosstimer.dock import tk_image
            for c, it in jobs:
                try:
                    if not c["strip"].winfo_exists():
                        continue
                    ph = tk_image(atlas.item_image(it.get("game_item_id"), (24, 24)))
                    box = tk.Frame(c["strip"], bg="#1a1610", highlightthickness=1, highlightbackground="#2e2519", width=28, height=28)
                    box.pack(side="left", padx=(0, 4), pady=(0, 4))
                    box.pack_propagate(False)
                    if ph:
                        c["st"]["imgs"].append(ph)
                        tk.Label(box, image=ph, bg="#1a1610", bd=0).pack(expand=True)
                    else:
                        tk.Label(box, text=(it["item_name"] or "?")[:1].upper(), bg="#1a1610", fg=MUT, font=("Segoe UI", 9, "bold"), bd=0).pack(expand=True)
                except tk.TclError:
                    pass
            self.recent_sc.refresh(330)
        self.root.after(150, done)

    def _fill_detail(self, box, r, st):
        """Parte aberta pelo +: cada item com quantidade e preço, e o ponto da loja no mapa (recorte com zoom e alfinete)."""
        for w in box.winfo_children():
            w.destroy()
        bg = "#0d0b08"
        items = st["items"] or []
        tk.Label(box, text="À VENDA", bg=bg, fg=ORANGE, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(2, 2))
        if not items:
            tk.Label(box, text="Nenhum item registrado.", bg=bg, fg=MUT, font=("Segoe UI", 9), anchor="w").pack(fill="x")
        for it in items:
            line = tk.Frame(box, bg=bg)
            line.pack(fill="x", pady=1)
            ph = None
            try:
                from bosstimer.dock import tk_image
                ph = tk_image(atlas.item_image(it.get("game_item_id"), (20, 20)))
            except Exception:
                pass
            if ph:
                st["imgs"].append(ph)
                tk.Label(line, image=ph, bg=bg, bd=0).pack(side="left", padx=(0, 6))
            tk.Label(line, text=f"{it['item_name']}  ×{it['quantity']}", bg=bg, fg=TXT, font=("Segoe UI", 9), anchor="w").pack(side="left")
            tk.Label(line, text=f"{it['price']:,}".replace(",", "."), bg=bg, fg=GOLD_LT, font=("Segoe UI", 9, "bold")).pack(side="right")
        tk.Label(box, text="ONDE FICA", bg=bg, fg=ORANGE, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(8, 2))
        where = tk.Label(box, text=f"{self._map_name(r['map_id'])}", bg=bg, fg=MUT, font=("Segoe UI", 9), anchor="w", justify="left")
        where.pack(fill="x")
        if r.get("x") is None or r.get("y") is None:
            where.config(text=f"{self._map_name(r['map_id'])} · ponto exato não informado")
            return
        holder = tk.Label(box, text="Carregando o mapa…", bg=bg, fg=MUT, font=("Segoe UI", 9), anchor="w")
        holder.pack(fill="x", pady=(2, 0))
        out = {}

        def work():
            try:
                out["img"] = self._shop_map_crop(r["map_id"], float(r["x"]), float(r["y"]), 330, 150)
            except Exception:
                out["img"] = None
        threading.Thread(target=work, daemon=True).start()

        def done():
            if "img" not in out:
                return self.root.after(150, done)
            if not holder.winfo_exists():
                return
            from bosstimer.dock import tk_image
            ph = tk_image(out["img"])
            if ph:
                st["imgs"].append(ph)
                holder.config(image=ph, text="")
            else:
                holder.config(text="Não foi possível carregar o mapa.")
            self.recent_sc.refresh(330)
        self.root.after(150, done)

    def _shop_map_crop(self, map_id, x, y, w, h, zoom=3.2):
        """Mapa da vila (imagem do site) com zoom no ponto da loja e um alfinete vermelho; PIL RGBA ou None."""
        from PIL import Image, ImageDraw
        im = atlas.image(f"mundo/mapas/{map_id}.webp")
        if im is None:
            return None
        iw, ih = im.size
        k = max(w * zoom / iw, h / ih)
        big = im.resize((max(w, int(iw * k)), max(h, int(ih * k))), Image.LANCZOS)
        bw, bh = big.size
        px, py = x * bw, y * bh
        left = int(min(max(0, px - w / 2), bw - w))
        top = int(min(max(0, py - h / 2), bh - h))
        crop = big.crop((left, top, left + w, top + h)).convert("RGBA")
        d = ImageDraw.Draw(crop)
        cx, cy = px - left, py - top
        d.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), fill=(229, 72, 77, 255), outline=(255, 255, 255, 255), width=3)
        d.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=(255, 255, 255, 255))
        return crop

    def _open_shop(self, r):
        self.show("busca")
        self._set_chip("shop")
        self._pick_shop(r)

    # ---------- configurações (conteúdo montado pelo Dock) ----------
    def config_parent(self):
        f = self.pages["config"]
        f.configure(bg=self.dock_bg())
        return f

    def dock_bg(self):
        from bosstimer import dock
        return dock.BG

    # ---------- tecla da Central ----------
    def _paint_key(self):
        k = self.cfg.get("toggle_key", "insert")
        self.key_btn.config(text="⌨  " + (k.title() if k != "off" else "Sem tecla") + "  ▾")

    def _key_menu(self):
        m = tk.Menu(self.win, tearoff=0, bg=CARD, fg=TXT, activebackground=ORANGE, activeforeground="#1a1008", bd=0, font=("Segoe UI", 10))
        cur = self.cfg.get("toggle_key", "insert")

        def pick(k):
            self.cfg["toggle_key"] = k
            self.dock._save_cfg()
            self._paint_key()
        for k in list(self.overlay.TOGGLE_KEYS) + ["off"]:
            m.add_command(label=("✔ " if k == cur else "    ") + (k.title() if k != "off" else "Nenhuma (só pela bandeja)"), command=lambda k=k: pick(k))
        m.tk_popup(self.key_btn.winfo_rootx(), self.key_btn.winfo_rooty() + self.key_btn.winfo_height())

    # ---------- abrir / fechar / navegar ----------
    def show(self, name):
        self.tab = name
        for n, pg in self.pages.items():
            if n == name:
                pg.pack(fill="both", expand=True)
            else:
                pg.pack_forget()
        for n, b in self.tab_btns.items():
            on = n == name
            b.normal = ORANGE if on else CARD
            b.recolor(fill=b.normal, outline=ORANGE if on else OUT)
            if n == "config":
                b.lab.config(fg="#1a1008" if on else "#cfc6b6")
            else:
                b.lab.config(fg="#1a1008" if on else TXT, font=("Segoe UI", 10, "bold" if on else "normal"))
        if name in ("mapa", "lojas", "registro"):
            self.win.update_idletasks()
            fit_all(self.pages[name])
        if name == "registro":
            self._reg_n = -1
        if name == "lojas":
            self._load_recent()
        if name == "bosses":
            self.rebuild_rows(self.overlay.timers.snapshot())
        if name == "busca":
            self.entry.focus_set()
            if not self.q.get().strip():
                self._search()

    def _screen_pos(self):
        """Onde abrir: a posição que o jogador deixou; senão, no centro da janela do jogo."""
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        xy = self.cfg.get("central_xy")
        if isinstance(xy, (list, tuple)) and len(xy) == 2:
            x, y = int(xy[0]), int(xy[1])
            if -W + 120 < x < sw - 120 and 0 <= y < sh - 80:
                return x, y
        hw = core.find_window(self.title_fn())
        rc = core.client_rect(hw) if hw else None
        if rc:
            return rc[0] + max(0, (rc[2] - rc[0] - W) // 2), rc[1] + max(0, (rc[3] - rc[1] - H) // 2)
        return 200, 100

    def _dock_right(self):
        hw = core.find_window(self.title_fn())
        rc = core.client_rect(hw) if hw else None
        sw = self.win.winfo_screenwidth()
        x = (rc[2] - W - 16) if rc else sw - W - 16
        y = (rc[1] + 40) if rc else 40
        self.win.geometry(f"+{max(0, x)}+{max(0, y)}")
        self._save_pos()

    def _save_pos(self):
        self.cfg["central_xy"] = [self.win.winfo_x(), self.win.winfo_y()]
        self.dock._save_cfg_later()

    def open(self, tab=None):
        if tab:
            self.show(tab)
        if not self.visible:
            x, y = self._screen_pos()
            self.win.geometry(f"{W}x{H}+{x}+{y}")
            self.win.deiconify()
            self.visible = True
            self.win.lift()
        self.win.focus_force()
        try:
            core.user32.SetForegroundWindow(core.user32.GetParent(self.win.winfo_id()) or self.win.winfo_id())
        except Exception:
            pass
        self.entry.focus_set() if self.tab == "busca" else None
        self.overlay.update_masks()

    def close(self):
        if not self.visible:
            return
        for hide in self._tip_hides:
            hide()
        self.win.withdraw()
        self.visible = False
        self.overlay.update_masks()
        try:   # devolve o teclado ao jogo
            core.user32.SetForegroundWindow(core.find_window(self.title_fn()))
        except Exception:
            pass

    def minimize(self):
        """Esconder tudo: fecha a Central e manda a lista flutuante para a bandeja do relógio (volta pelo ícone ou pela tecla)."""
        self.close()
        if not self.overlay.hidden:
            self.overlay.hide_to_tray()

    def toggle(self):
        (self.close if self.visible else self.open)()

    def _drag_start(self, e):
        self._dx, self._dy = e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y()

    def _drag(self, e):
        self.win.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _drag_end(self, e):
        self._save_pos()

    # ---------- chamado a cada tick do Overlay ----------
    def update(self, now, snap=()):
        o = self.overlay
        self.tab_btns["bosses"].config(text=f"Timers ({len(snap)})" if snap else "Timers")
        on = bool(self.cfg.get("shop_token"))
        self.acc_chip.config(text="● Conta conectada" if on else "○ Sem conta")
        if not self.visible:
            return
        if self.tab == "busca" and not self.q.get().strip() and self.dock.atlas.ready and not getattr(self, "_sugg_done", False) and self._chip != "shop":
            self._sugg_done = True
            self._search()
        for paint in self._togs:
            try:
                paint()
            except tk.TclError:
                pass
        st = getattr(self.dock.oremap, "status", "")
        if self.tab == "mapa":
            self.map_status.config(text=("Mapa-múndi aberto no jogo · " + st) if self.dock.layout is not None else "Mapa-múndi fechado · abra no jogo com a tecla ao lado")
            self.map_key_lab.config(text="Tecla do mapa-múndi: " + self.dock.vk_name(self.dock._map_vk()))
        if self.tab == "registro":
            self._paint_group(o.code())
            if self._reg_n != len(o.events):
                self._reg_n = len(o.events)
                self._render_registro()
        if self.tab == "bosses":
            pn = o.scanner.panel if self.cfg.get("show_live") else None
            if pn:
                self.live_lab.config(text=f"◉ {(pn['name'] or 'boss ?').title()}   vida {pn['ratio']:.0%}")
                self.live_fill.place(relwidth=pn["ratio"])
                if not self.live_bar.winfo_ismapped():
                    self.live_bar.pack(fill="x", before=self.rows_sc)
            else:
                self.live_lab.config(text="")
                self.live_bar.pack_forget()
        if self.tab == "lojas":
            reading = self._reading_on()
            self.shop_state.config(text=("Leitura ligada." if reading else "Leitura desligada.") + ("  Conta conectada." if on else "  Conecte a conta em Configurações para registrar."),
                                   fg=GOLD_LT if reading and on else MUT)
