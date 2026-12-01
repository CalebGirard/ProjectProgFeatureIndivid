import csv
import logging
import time
from tkinter import ttk, filedialog

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter

GREEN = "#0ecb81"
RED = "#f6465d"
GREY = "#848e9c"
TEXT = "#eaecef"
CARD = "#181a20"
DARK = "#121418"
GRID = "#2b313a"

# convertir la valeur en text formater d'argent
def money(value, signed=False):
    body = f"${abs(value):,.2f}"
    if signed:
        return ("+" if value >= 0 else "-") + body
    return ("-" if value < 0 else "") + body

def pct(value, signed=True):
    return f"{value:+.2f} %" if signed else f"{value:.2f} %"

# Determiner la couleur du pnl (profit and loss) selon la valeur
def pnl_color(value):
    return GREEN if value >= 0 else RED


def axis_money(value, _pos=None):
    height = abs(value)
    if height >= 1e9:
        return f"{value / 1e9:.1f}G"
    if height >= 1e6:
        return f"{value / 1e6:.1f}M"
    if height >= 1e3:
        return f"{value / 1e3:.0f}k"
    return f"{value:.0f}"

# Calcul des statistiques du portfolio
def calculer_portfolio_stats(engine):
    # on obtient les informations du joueur
    username = engine.username
    trades, pstats = engine.get_trade_data(username)

    # on obtient une "snapshot" (image) de la valeur du joueur
    wealth = engine.snapshot_wealth(username)

    # on s'assure que wealth existe sinon on remplace par les valeurs par defaults (0,0,0)
    cash, holdings, loans = wealth if wealth else (0.0, 0.0, 0.0)

    # on calcule la valeur total dont argent + (valeur total portfolio) - debts
    net_worth = cash + holdings - loans

    # si on pas de baseline de networth, on la set ou networth calculer
    baseline = engine.networth_baseline
    if baseline is None:
        baseline = net_worth

    # on obtient le portfolio du joueur
    portfolio = (engine.database.get("portfolios") or {}).get(username, {})

    # on obtient la base
    basis = pstats.get("basis", {})
    
    # on calcules les positions
    positions = []
    unrealized_by_ticker = {}
    for ticker, qty in sorted(portfolio.items()):
        stock = engine.market.get_stock_by_ticker(ticker) if engine.market else None
        if stock is None or qty <= 0:
            continue
        
        price = float(stock.price)
        avg = float(basis.get(ticker, {}).get("avg", price))
        pnl = (price - avg) * qty
        positions.append(
            {
                "ticker": ticker,
                "name": stock.name,
                "qty": qty,
                "avg": avg,
                "price": price,
                "value": price * qty,
                "pnl": pnl,
                "pnl_pct": (price / avg - 1) * 100 if avg > 0 else 0.0,
            }
        )
        unrealized_by_ticker[ticker] = pnl
    positions.sort(key=lambda p: p["value"], reverse=True)

    # on cree un dictionaire du total realiser par ticker
    realized_by_ticker = dict(pstats.get("realized", {}))
    names = dict(pstats.get("names", {}))

    # total actuel
    realized_total = sum(realized_by_ticker.values())

    # total theorique
    unrealized_total = sum(unrealized_by_ticker.values())

    # on calcul le total de profit, des stocks et autres
    stocks_total = realized_total + unrealized_total
    total_profit = net_worth - baseline
    other = total_profit - stocks_total

    # on obtient les sources selon les ticker des stocks avec les quels on a interagit
    sources = []
    for ticker in set(realized_by_ticker) | set(unrealized_by_ticker):
        value = realized_by_ticker.get(ticker, 0.0) + unrealized_by_ticker.get(
            ticker, 0.0
        )
        sources.append((ticker, value))
    sources.sort(key=lambda item: abs(item[1]), reverse=True)
    
    # on ajoute le casino et la banques dans les sources de profit
    if abs(other) >= 0.01:
        sources.append(("Casino / banque", other))

    # on obtient le nombre de trade profitable, ainsi que non profitables et le nombre de trade total fermer
    wins = pstats.get("wins", 0)
    losses = pstats.get("losses", 0)
    closed = wins + losses

    # on trouve dans les trades, le meilleur et le pire en terme de pnl (profit and loss)
    sells = [t for t in trades if t.get("pnl") is not None]
    best = max(sells, key=lambda t: t["pnl"], default=None)
    worst = min(sells, key=lambda t: t["pnl"], default=None)

    # on retourne tout les valeurs dans un dictionaire pour l'utilisation dans le UI
    return {
        "username": username,
        "cash": cash,
        "holdings": holdings,
        "loans": loans,
        "net_worth": net_worth,
        "baseline": baseline,
        "total_profit": total_profit,
        "total_profit_pct": (total_profit / baseline * 100) if baseline else 0.0,
        "realized_total": realized_total,
        "unrealized_total": unrealized_total,
        "other": other,
        "sources": sources,
        "names": names,
        "wins": wins,
        "losses": losses,
        "win_rate": (wins / closed * 100) if closed else None,
        "volume": pstats.get("volume", 0.0),
        "positions": positions,
        "trades": trades,
        "best_trade": best,
        "worst_trade": worst,
        "history": list(engine.networth_history),
    }

class UserStatsView(ctk.CTkFrame):
    def __init__(self, master, controller, engine):
        super().__init__(master, fg_color="#0b0e11")
        self.controller = controller
        self.engine = engine
        self._data = None
        self._history_sig = None
        self._history_filter = "Tout"

        self._setup_config()
        self.build_page()
        self._auto_refresh()

    def _setup_config(self):
        style = ttk.Style()
        style.theme_use("default")
        style.configure(
            "Stats.Treeview",
            background=DARK,
            foreground=TEXT,
            fieldbackground=DARK,
            rowheight=24,
            borderwidth=0,
            font=("Consolas", 10),
        )
        style.configure(
            "Stats.Treeview.Heading",
            background=GRID,
            foreground=TEXT,
            relief="flat",
            font=("Arial", 10, "bold"),
        )
        style.map(
            "Stats.Treeview",
            background=[("selected", "#2d2d30")],
            foreground=[("selected", TEXT)],
        )
        style.map("Stats.Treeview.Heading", background=[("active", "#363c4e")])

    def build_page(self):
        self.scroll = ctk.CTkScrollableFrame(self, fg_color="#0b0e11")
        self.scroll.pack(fill="both", expand=True)
        page = self.scroll
        page.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(page, fg_color=CARD, corner_radius=6, height=48)
        header.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 3))
        self.title_label = ctk.CTkLabel(
            header, text="Statistiques du portefeuille", font=("Arial", 20, "bold")
        )
        self.title_label.pack(side="left", padx=14, pady=10)
        self.player_label = ctk.CTkLabel(header, text="", text_color=GREY, font=("Arial", 12))
        self.player_label.pack(side="right", padx=14)

        cards = ctk.CTkFrame(page, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", padx=3, pady=0)
        cards.grid_columnconfigure((0, 1, 2), weight=1, uniform="cards")

        self.cards = {}
        titles = [
            ("net", "VALEUR NETTE"),
            ("profit", "PROFIT TOTAL"),
            ("realized", "PROFIT RÉALISÉ"),
            ("unrealized", "PROFIT LATENT"),
            ("split", "LIQUIDITÉS / ACTIONS"),
            ("winrate", "TAUX DE RÉUSSITE"),
        ]

        for index, (key, title) in enumerate(titles):
            card = ctk.CTkFrame(cards, fg_color=CARD, corner_radius=8)
            card.grid(row=index // 3, column=index % 3, sticky="nsew", padx=3, pady=3)

            ctk.CTkLabel(
                card, text=title, text_color=GREY, font=("Arial", 10, "bold")
            ).pack(anchor="w", padx=12, pady=(10, 0))

            value = ctk.CTkLabel(card, text="-", font=("Arial", 20, "bold"), text_color=TEXT)
            value.pack(anchor="w", padx=12)

            sub = ctk.CTkLabel(card, text="", text_color=GREY, font=("Arial", 11))
            sub.pack(anchor="w", padx=12, pady=(0, 10))

            self.cards[key] = (value, sub)

        self.extra_label = ctk.CTkLabel(
            page, text="", text_color=GREY, font=("Arial", 11), anchor="w", justify="left"
        )
        self.extra_label.grid(row=2, column=0, sticky="ew", padx=14, pady=(2, 4))

        charts = ctk.CTkFrame(page, fg_color="transparent")
        charts.grid(row=3, column=0, sticky="ew", padx=3)
        charts.grid_columnconfigure(0, weight=3)
        charts.grid_columnconfigure(1, weight=2)

        self.nw_fig = Figure(figsize=(5, 3), facecolor=CARD)
        self.nw_ax = self.nw_fig.add_subplot(111)
        self.nw_canvas = self._chart_frame(charts, self.nw_fig, 0, (3, 3))

        self.src_fig = Figure(figsize=(4, 3), facecolor=CARD)
        self.src_ax = self.src_fig.add_subplot(111)
        self.src_canvas = self._chart_frame(charts, self.src_fig, 1, (3, 3))

        self.tabs = ctk.CTkTabview(
            page,
            height=330,
            fg_color=CARD,
            segmented_button_selected_color="#2d2d30",
            segmented_button_unselected_color=CARD,
        )

        self.tabs.grid(row=4, column=0, sticky="ew", padx=6, pady=(3, 10))

        self.history_tab = self.tabs.add("Historique des transactions")
        self.positions_tab = self.tabs.add("Positions ouvertes")

        self._build_history_tab()
        self._build_positions_tab()

    def _chart_frame(self, parent, fig, column, pad):
        frame = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=6, height=290)
        frame.grid(row=0, column=column, sticky="nsew", padx=pad, pady=3)
        frame.pack_propagate(False)

        canvas = FigureCanvasTkAgg(fig, master=frame)
        canvas.get_tk_widget().pack(fill="both", expand=True, padx=4, pady=4)

        return canvas

    def _make_tree(self, parent, columns):
        wrapper = ctk.CTkFrame(parent, fg_color="transparent")
        wrapper.pack(fill="both", expand=True)

        tree = ttk.Treeview(
            wrapper,
            columns=[c[0] for c in columns],
            show="headings",
            style="Stats.Treeview",
            selectmode="browse",
        )

        for col_id, title, width, anchor in columns:
            tree.heading(col_id, text=title)
            tree.column(col_id, width=width, anchor=anchor, stretch=True)

        scrollbar = ctk.CTkScrollbar(wrapper, command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)

        tree.tag_configure("gain", foreground=GREEN)
        tree.tag_configure("loss", foreground=RED)
        tree.tag_configure("buy", foreground=TEXT)

        return tree

    def _build_history_tab(self):
        controls = ctk.CTkFrame(self.history_tab, fg_color="transparent")
        controls.pack(fill="x", pady=(0, 6))

        self.filter_buttons = ctk.CTkSegmentedButton(
            controls,
            values=["Tout", "Achats", "Ventes"],
            command=self._on_filter_change,
            selected_color="#2d2d30",
        )

        self.filter_buttons.set("Tout")
        self.filter_buttons.pack(side="left")

        self.search_entry = ctk.CTkEntry(
            controls,
            placeholder_text="Filtrer par action (ex. AAPL)",
            width=200,
            fg_color=GRID,
            border_width=0,
        )
        self.search_entry.pack(side="left", padx=10)
        self.search_entry.bind("<KeyRelease>", lambda _e: self._force_history_refresh())

        ctk.CTkButton(
            controls,
            text="Exporter en CSV",
            width=130,
            fg_color=GRID,
            hover_color="#363c4e",
            command=self.export_csv,
        ).pack(side="right")

        self.history_count = ctk.CTkLabel(controls, text="", text_color=GREY, font=("Arial", 11))
        self.history_count.pack(side="right", padx=12)

        self.history_tree = self._make_tree(
            self.history_tab,
            [
                ("n", "#", 45, "e"),
                ("day", "Jour", 55, "e"),
                ("time", "Heure", 75, "center"),
                ("type", "Type", 95, "center"),
                ("ticker", "Action", 70, "w"),
                ("qty", "Qté", 60, "e"),
                ("price", "Prix", 90, "e"),
                ("total", "Total", 105, "e"),
                ("avg", "Prix moyen payé", 110, "e"),
                ("pnl", "Profit $", 100, "e"),
                ("pnlpct", "Profit %", 80, "e"),
            ],
        )

    def _build_positions_tab(self):
        self.positions_tree = self._make_tree(
            self.positions_tab,
            [
                ("ticker", "Action", 80, "w"),
                ("name", "Nom", 220, "w"),
                ("qty", "Qté", 70, "e"),
                ("avg", "Prix moyen payé", 120, "e"),
                ("price", "Prix actuel", 100, "e"),
                ("value", "Valeur", 110, "e"),
                ("pnl", "Profit latent $", 120, "e"),
                ("pnlpct", "Profit latent %", 110, "e"),
            ],
        )

    def _on_filter_change(self, value):
        self._history_filter = value
        self._force_history_refresh()

    def _force_history_refresh(self):
        self._history_sig = None
        if self._data is not None:
            self._update_history(self._data)

    def _filtered_trades(self, trades):
        wanted = self._history_filter
        query = self.search_entry.get().strip().lower()
        rows = []
        for t in reversed(trades):
            if wanted == "Achats" and t["side"] != "buy":
                continue
            if wanted == "Ventes" and t["side"] != "sell":
                continue
            if query and query not in t["ticker"].lower() and query not in t["name"].lower():
                continue
            rows.append(t)
        return rows

    def export_csv(self):
        if self._data is None:
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile="historique_transactions.csv",
            title="Exporter l'historique",
        )
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=";")
            writer.writerow(
                ["N", "Jour", "Heure", "Type", "Auto", "Action", "Nom", "Quantite",
                 "Prix", "Total", "Prix moyen paye", "Profit $", "Profit %"]
            )
            for t in self._data["trades"]:
                writer.writerow(
                    [
                        t["id"],
                        t["iteration"],
                        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t["time"])),
                        "Achat" if t["side"] == "buy" else "Vente",
                        "oui" if t.get("auto") else "non",
                        t["ticker"],
                        t["name"],
                        t["qty"],
                        f"{t['price']:.4f}",
                        f"{t['total']:.2f}",
                        f"{t['avg_cost']:.4f}",
                        "" if t["pnl"] is None else f"{t['pnl']:.2f}",
                        "" if t["pnl_pct"] is None else f"{t['pnl_pct']:.2f}",
                    ]
                )

    def _auto_refresh(self):
        try:
            if self.winfo_viewable():
                self.refresh()
        except Exception:
            logging.exception("Erreur lors de l'actualisation des statistiques")
        self.after(2000, self._auto_refresh)

    def refresh(self):
        data = calculer_portfolio_stats(self.engine)
        self._data = data
        self.player_label.configure(
            text=f"Joueur : {data['username']}  ·  Jour {self.engine.iteration}"
        )
        self._update_cards(data)
        self._update_networth_chart(data)
        self._update_sources_chart(data)
        self._update_history(data)
        self._update_positions(data)

    def _update_cards(self, d):

        def put(key, text, sub, color=TEXT):
            value, sub_label = self.cards[key]
            value.configure(text=text, text_color=color)
            sub_label.configure(text=sub)

        put("net", money(d["net_worth"]), f"Départ : {money(d['baseline'])}")

        put(
            "profit",
            money(d["total_profit"], True),
            pct(d["total_profit_pct"]),
            pnl_color(d["total_profit"]),
        )

        put(
            "realized",
            money(d["realized_total"], True),
            "Ventes terminées",
            pnl_color(d["realized_total"]),
        )

        put(
            "unrealized",
            money(d["unrealized_total"], True),
            "Positions encore ouvertes",
            pnl_color(d["unrealized_total"]),
        )

        put("split", money(d["cash"]), f"Actions : {money(d['holdings'])}")

        if d["win_rate"] is None:
            put("winrate", "—", "Aucune vente pour l'instant")
        else:
            put(
                "winrate",
                f"{d['win_rate']:.0f} %",
                f"{d['wins']} gagnante(s) · {d['losses']} perdante(s)",
                GREEN if d["win_rate"] >= 50 else RED,
            )

        extras = []
        if d["best_trade"]:
            b = d["best_trade"]
            extras.append(
                f"Meilleure vente : {b['ticker']} {money(b['pnl'], True)} ({pct(b['pnl_pct'])})"
            )

        if d["worst_trade"]:
            w = d["worst_trade"]
            extras.append(
                f"Pire vente : {w['ticker']} {money(w['pnl'], True)} ({pct(w['pnl_pct'])})"
            )

        extras.append(f"Volume échangé : {money(d['volume'])}")

        if d["loans"] > 0:
            extras.append(f"Prêts en cours : {money(d['loans'])}")

        self.extra_label.configure(text="   ·   ".join(extras))

    def _style_axes(self, ax, title):
        ax.set_facecolor(CARD)
        ax.tick_params(colors=GREY, labelsize=8)

        for spine in ax.spines.values():
            spine.set_color(GRID)

        ax.grid(True, color=GRID, linestyle="--", linewidth=0.5)
        ax.set_axisbelow(True)
        ax.set_title(title, color=TEXT, fontsize=10, loc="left")

    def _placeholder(self, ax, text):
        ax.text(
            0.5, 0.5, text, transform=ax.transAxes, ha="center", va="center",
            color=GREY, fontsize=10, wrap=True,
        )
        ax.set_xticks([])
        ax.set_yticks([])

    def _update_networth_chart(self, d):
        ax = self.nw_ax
        ax.clear()
        self._style_axes(ax, "Valeur nette au fil du temps")
        history = d["history"]
        if len(history) < 2:
            self._placeholder(ax, "La courbe apparaîtra après quelques jours de simulation.")
        else:
            xs = [h[0] for h in history]
            ys = [h[1] for h in history]
            base = d["baseline"]

            ax.plot(xs, ys, color=GREEN if ys[-1] >= base else RED, linewidth=1.6)
            ax.axhline(base, color=GREY, linestyle="--", linewidth=0.8)

            ax.fill_between(
                xs, ys, base, where=[y >= base for y in ys],
                color=GREEN, alpha=0.15, interpolate=True,
            )

            ax.fill_between(
                xs, ys, base, where=[y < base for y in ys],
                color=RED, alpha=0.15, interpolate=True,
            )

            at = dict(history)

            for side, marker, color in (("buy", "^", GREEN), ("sell", "v", RED)):
                pts = [
                    (t["iteration"], at[t["iteration"]])
                    for t in d["trades"]
                    if t["side"] == side and t["iteration"] in at
                ]
                if pts:
                    ax.scatter(
                        [p[0] for p in pts], [p[1] for p in pts],
                        marker=marker, color=color, s=40, zorder=3,
                        edgecolors="#0b0e11", linewidths=0.5,
                    )

            ax.yaxis.set_major_formatter(FuncFormatter(axis_money))
            ax.set_xlabel("Jours", color=GREY, fontsize=8)

        self.nw_fig.tight_layout()
        self.nw_canvas.draw_idle()

    def _update_sources_chart(self, d):
        ax = self.src_ax
        ax.clear()
        self._style_axes(ax, "D'où vient votre argent ?")
        sources = sorted(d["sources"], key=lambda s: abs(s[1]), reverse=True)[:8]

        if not sources:
            self._placeholder(ax, "Faites une transaction pour voir vos sources de profit.")
        else:
            sources.reverse()

            labels = [s[0] for s in sources]
            values = [s[1] for s in sources]

            bars = ax.barh(labels, values, color=[pnl_color(v) for v in values], height=0.6)
            ax.axvline(0, color=GREY, linewidth=0.8)
            ax.xaxis.set_major_formatter(FuncFormatter(axis_money))
            span = max(abs(v) for v in values) or 1
            for bar, value in zip(bars, values):
                ax.text(
                    value + (span * 0.02 if value >= 0 else -span * 0.02),
                    bar.get_y() + bar.get_height() / 2,
                    money(value, True),
                    va="center",
                    ha="left" if value >= 0 else "right",
                    color=TEXT,
                    fontsize=7,
                )

            ax.margins(x=0.35)

            ax.grid(True, axis="x", color=GRID, linestyle="--", linewidth=0.5)
            ax.grid(False, axis="y")

        self.src_fig.tight_layout()
        self.src_canvas.draw_idle()

    def _update_history(self, d):
        trades = d["trades"]

        sig = (
            len(trades),
            trades[-1]["id"] if trades else 0,
            self._history_filter,
            self.search_entry.get().strip().lower(),
        )

        if sig == self._history_sig:
            return
        self._history_sig = sig

        tree = self.history_tree
        tree.delete(*tree.get_children())
        rows = self._filtered_trades(trades)

        for t in rows:
            is_buy = t["side"] == "buy"
            kind = "ACHAT" if is_buy else "VENTE"

            if t.get("auto"):
                kind += " (auto)"
            if is_buy:
                pnl_text = pct_text = "—"
                tag = "buy"
            else:
                pnl_text = money(t["pnl"], True)
                pct_text = pct(t["pnl_pct"])
                tag = "gain" if t["pnl"] >= 0 else "loss"

            tree.insert(
                "",
                "end",
                tags=(tag,),
                values=(
                    t["id"],
                    t["iteration"],
                    time.strftime("%H:%M:%S", time.localtime(t["time"])),
                    kind,
                    t["ticker"],
                    t["qty"],
                    f"{t['price']:,.2f}",
                    money(t["total"]),
                    f"{t['avg_cost']:,.2f}",
                    pnl_text,
                    pct_text,
                ),
            )

        if not trades:
            self.history_count.configure(text="Aucune transaction pour l'instant")
        else:
            self.history_count.configure(text=f"{len(rows)} / {len(trades)} transactions")

    def _update_positions(self, d):
        tree = self.positions_tree
        tree.delete(*tree.get_children())
        for p in d["positions"]:
            tree.insert(
                "",
                "end",
                tags=("gain" if p["pnl"] >= 0 else "loss",),
                values=(
                    p["ticker"],
                    p["name"],
                    p["qty"],
                    f"{p['avg']:,.2f}",
                    f"{p['price']:,.2f}",
                    money(p["value"]),
                    money(p["pnl"], True),
                    pct(p["pnl_pct"]),
                ),
            )