from Users.userbase import Userbase
from market.market import Market
from Database import Database
from random_events.random_events import random_eventer
from Bank.bank import Bank
import customtkinter as ctk
import copy
import json
import time
import math
from settings_store import SettingsStore, sanitize_config

class Engine:
    def __init__(
        self,
        starting_cash_def=50000,
        market_def=200,
        chaos_def=1.0,
        nbusers_def=500,
        diff_mul_def=1.0,
    ):
        self.username = "host"
        self.database = Database("host", True)
        self.database.rawMsgCallback = self.rawMsgCallback
        self.database.newConnCallback = self.newPlayer
        self.database.bankActionCallback = self.process_bank_action

        self.settings_store = SettingsStore()

        defaults = {
            "num_stocks": market_def,
            "num_users": nbusers_def,
            "chaos": chaos_def,
            "difficulty": diff_mul_def,
            "starting_cash": starting_cash_def,
        }

        saved_config, saved_auto = self.settings_store.load(defaults)

        self.doautobuy = ctk.BooleanVar(value=saved_auto["enabled"])
        self.autobuyprice = ctk.StringVar(value=saved_auto["buy_price"])
        self.selectedstock = ctk.StringVar(value="")
        self.autosellprice = ctk.StringVar(value=saved_auto["sell_price"])
        self.autobuyammount = ctk.StringVar(value=saved_auto["amount"])
        
        # on ajoute la fonction save_settings() comme chose qui doit s'executer lorsqu'on change une valeurs
        for var in (self.doautobuy,self.autobuyprice,self.autosellprice,self.autobuyammount):
            var.trace_add("write", lambda *_: self.save_settings())

        self.autobuyrefresh = None
        self.onMarketLoaded = None
        self.database.startThread()
        self.config = saved_config
        self.rebuild()

    def save_settings(self):
        # on save les settings pour le auto buy/sell dans le fichier json creer par le settings_store
        self.settings_store.save(
            self.config,
            {
                "enabled": bool(self.doautobuy.get()),
                "amount": self.autobuyammount.get(),
                "buy_price": self.autobuyprice.get(),
                "sell_price": self.autosellprice.get(),
            },
        )

    def rebuild(self, config_changes=None):
        self.username = "host"
        if config_changes:
            self.config.update(sanitize_config(config_changes, self.config))
            self.save_settings()
        else:
            self.database.set("playerlist", [self.username])
        self.database.setPath("cash:host", self.config["starting_cash"])
        self.database.set("messages", [])
        self.hosting = True
        self.market = Market(self.config["num_stocks"])
        self.eventer = random_eventer(chaos=self.config["chaos"], market=self.market)
        self.iteration = 0
        self.userbase = Userbase(self.config["num_users"], self.config["difficulty"])
        self.database.set("tick", {"iteration": 0, "prices": {}})
        self.snapshot_id = None
        self.needSnapshot = True
        self.userbase.build_T1s()
        self.userbase.build_T2s()
        self.userbase.build_T3s()
        self.userbase.build_T4s()
        self.bank = Bank()
        self.bank.add_player(self.username)
        self._reset_stats()

    def _reset_stats(self):
        # on reset les statistiques de l'application
        self.trades = {}
        self.trade_stats = {}
        self.trade_counter = 0
        self.networth_history = []
        self.networth_baseline = None
        self._nw_key = None
        self.database.set("trades", {})
        self.database.set("trade_stats", {})

    def _record_trade(self, username, side, stock, qty, auto=False):

        price = float(stock.price)

        # on obtient met les valeurs par defaults dans les statistiques
        stats = self.trade_stats.setdefault(
            username,
            {"realized": {}, "names": {}, "basis": {}, "wins": 0, "losses": 0, "volume": 0.0},
        )


        stats["names"][stock.ticker] = stock.name
        basis = stats["basis"].get(stock.ticker, {"qty": 0, "avg": price})

        avg_cost = basis["avg"]
        pnl = pnl_pct = None

        if side == "buy":
            # si on achete on calcule la quantite, le avg
            new_qty = basis["qty"] + qty
            basis["avg"] = (basis["qty"] * avg_cost + qty * price) / new_qty
            basis["qty"] = new_qty
            stats["basis"][stock.ticker] = basis
        else:
            # si on vent on calcule le pnl (profit and loss), le pnl_pct (pourcentage de profit and loss)
            pnl = (price - avg_cost) * qty

            pnl_pct = (price / avg_cost - 1) * 100 if avg_cost > 0 else 0.0

            stats["realized"][stock.ticker] = stats["realized"].get(stock.ticker, 0.0) + pnl

            # on met ajour le nombre de trades gagnant ou perdant selon si l'utilisateur a fait du profit
            stats["wins" if pnl > 0 else "losses"] += 1 if pnl != 0 else 0

            basis["qty"] -= qty

            if basis["qty"] <= 0:
                stats["basis"].pop(stock.ticker, None)
        
        # on met a jour le volume
        stats["volume"] += price * qty

        # on update le compteur de trades et l'historiques des trades
        self.trade_counter += 1
        log = self.trades.setdefault(username, [])
        log.append(
            {
                "id": self.trade_counter,
                "iteration": self.iteration,
                "time": time.time(),
                "side": side,
                "ticker": stock.ticker,
                "name": stock.name,
                "qty": qty,
                "price": price,
                "total": price * qty,
                "avg_cost": avg_cost,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "auto": bool(auto),
            }
        )

        # on garde seulement les 1000 derniers trades
        del log[:-1000]

        # on updates dans la database les stats et les trades
        self.database.set(
            "trades", {u: copy.deepcopy(t[-150:]) for u, t in self.trades.items()}
        )
        self.database.set("trade_stats", copy.deepcopy(self.trade_stats))

    def get_trade_data(self, username=None):
        username = username or self.username
        empty = {"realized": {}, "names": {}, "basis": {}, "wins": 0, "losses": 0, "volume": 0.0}
        
        # si on est le host, on peut directement acceder au information de trades de l'utilisateur
        if self.hosting:
            return list(self.trades.get(username, [])), self.trade_stats.get(username, empty)
        
        # sinon on demande a la base de donner
        trades = (self.database.get("trades") or {}).get(username, [])
        stats = (self.database.get("trade_stats") or {}).get(username, empty)

        return list(trades), stats

    def snapshot_wealth(self, username=None):
        username = username or self.username
        cash = self.database.getPath(f"cash:{username}")

        # on s'assure que cash est bien un nombre
        if isinstance(cash, bool) or not isinstance(cash, (int, float)):
            return None
        
        # on calcule la valeur total du portfolio
        holdings = 0.0
        positions = (self.database.get("portfolios") or {}).get(username, {})

        for ticker, qty in positions.items():
            stock = self.market.get_stock_by_ticker(ticker) if self.market else None
            if stock is not None:
                holdings += qty * stock.price

        # on obtient les debts du joueur
        try:
            loans = float(self.bank.get_total_loans(username))
        except Exception:
            loans = 0.0

        # on retourne le cash, la valeur du portfolio et les debts
        return float(cash), holdings, loans

    def record_networth(self):
        # on definie une clef
        key = (self.username, self.hosting)

        # si la clef est la mauvaise, on l'update a la bonne
        if key != self._nw_key:
            self._nw_key = key
            self.networth_history = []
            self.networth_baseline = None

        # on prend l'image de la valeur du joueur
        wealth = self.snapshot_wealth()
        if wealth is None:
            return
        # networth = cash + (valeur portfolio) - debt
        net = wealth[0] + wealth[1] - wealth[2]

        # si aucune base de networth on en definie une
        if self.networth_baseline is None:
            self.networth_baseline = net
        
        # si il y a deja eu une update de networth pour cette iteration de la simulation, on la met a jour
        # sinon on l'ajoute a la fin
        if self.networth_history and self.networth_history[-1][0] == self.iteration:
            self.networth_history[-1] = (self.iteration, net)
        else:
            self.networth_history.append((self.iteration, net))

        # on garde seulment les 5000 dernieres updates
        del self.networth_history[:-5000]

    def sell(self, username, ticker, x, auto=False):
        current_stock = self.market.get_stock_by_ticker(ticker)
        if current_stock is None or x <= 0:
            return False

        user_cash = self.database.getPath(f"cash:{username}")
        if user_cash is None:
            return False

        portfolios = dict(self.database.get("portfolios") or {})
        positions = dict(portfolios.get(username, {}))
        owned = positions.get(ticker, 0)
        if x > owned:
            return False

        spending = user_cash + x * current_stock.price
        self.database.setPath(f"cash:{username}", spending)

        positions[ticker] = owned - x
        if positions[ticker] == 0:
            del positions[ticker]

        portfolios[username] = positions
        self.database.set("portfolios", portfolios)

        current_stock.sell(x)
        self._record_trade(username, "sell", current_stock, x, auto)

        return True

    def buy(self, username, ticker, x, auto=False):
        current_stock = self.market.get_stock_by_ticker(ticker)
        if current_stock is None or x <= 0:
            return False

        user_cash = self.database.getPath(f"cash:{username}")
        cost = x * current_stock.price
        if user_cash is None or user_cash < cost:
            return False

        self.database.setPath(f"cash:{username}", user_cash - cost)
        portfolios = dict(self.database.get("portfolios") or {})

        positions = dict(portfolios.get(username, {}))
        positions[ticker] = positions.get(ticker, 0) + x

        portfolios[username] = positions
        self.database.set("portfolios", portfolios)

        current_stock.buy(x)
        self._record_trade(username, "buy", current_stock, x, auto)

        return True

    def newPlayer(self, username):
        self.database.setPath(f"cash:{username}", self.config["starting_cash"])
        self.bank.add_player(username)
        if self.market and self.market.stocks:
            self.database.set(
                "market",
                {
                    "id": time.time(),
                    "iteration": self.iteration,
                    "stocks": self.market.snapshot(),
                },
            )

        playerlist = list(self.database.get("playerlist") or [])
        playerlist.append(username)
        self.database.set("playerlist", playerlist)

        messages = list(self.database.get("messages") or [])
        messages.append(
            {"username": "[Notification]", "message": f"{username} just joined !"}
        )
        if len(messages) >= 40:
            messages.pop(0)
        self.database.set("messages", messages)
        self.sync_bank_state()

    def sync_bank_state(self):
        self.database.set("bank_state", {
            "stock_value": self.bank.stock_value,
            "stock_change_percent": self.bank.stock_change_percent,
            "stock_history": self.bank.stock_history,
            "player_loans": self.bank.player_loans
        })

    def process_bank_action(self, username, action, amount=None):
        if not self.hosting or action not in ("take_loan", "repay_loan", "repay_all"):
            return False

        self.bank.add_player(username)
        cash_path = f"cash:{username}"
        current_cash = self.database.getPath(cash_path)

        if isinstance(current_cash, bool) or not isinstance(current_cash, (int, float)):
            return False

        current_cash = float(current_cash)

        if not math.isfinite(current_cash) or current_cash < 0:
            return False

        if action == "take_loan":
            if not self.bank.take_loan(username, amount):
                return False
            self.database.setPath(cash_path, current_cash + float(amount))

        elif action == "repay_loan":
            if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                return False

            amount = float(amount)

            if not math.isfinite(amount) or amount <= 0:
                return False

            total_loans = self.bank.get_total_loans(username)

            if amount > total_loans or amount > current_cash:
                return False

            paid_amount = self.bank.repay_loan(username, amount)
            if paid_amount <= 0:
                return False

            self.database.setPath(cash_path, current_cash - paid_amount)

        elif action == "repay_all":
            total_loans = self.bank.get_total_loans(username)
            if total_loans <= 0 or current_cash < total_loans:
                return False

            paid_amount = self.bank.repay_loans(username)
            self.database.setPath(cash_path, current_cash - paid_amount)

        self.sync_bank_state()
        return True

    def request_bank_action(self, action, amount=None):
        if self.hosting:
            return self.process_bank_action(self.username, action, amount)

        self.database.sendAsClient(
            json.dumps(
                {
                    "type": "bank_action",
                    "username": self.username,
                    "data": {"action": action, "amount": amount},
                }
            )
        )
        return True

    def rawMsgCallback(self, username, msg):
        if msg["data"].startswith("/buy"):
            data = msg["data"].removeprefix("/buy ").split(" ")
            self.buy(username, data[0], int(data[1]))
        elif msg["data"].startswith("/sell"):
            data = msg["data"].removeprefix("/sell ").split(" ")
            self.sell(username, data[0], int(data[1]))
        else:
            messages = list(self.database.get("messages") or [])
            messages.append({"username": username, "message": msg["data"]})
            if len(messages) >= 40:
                messages.pop(0)
            self.database.set("messages", messages)

    def process_auto_trade(self):
        # on s'assure que l'auto buy est bien activer et que le market existe avant de continuer
        if not self.doautobuy.get() or not self.market:
            #print("Autobuy error/not active")
            return

        # on s'assure que le montant du nombre d'action a acheter est positif
        try:
            amount = int(self.autobuyammount.get())
            if amount <= 0:
                return
        except ValueError:
            #print("Invalid buy ammount")
            return

        # on s'assure que le buy et sell ammount sont bien des nombres
        try:
            sell_target = float(self.autosellprice.get()) if self.autosellprice.get().strip() else None
        except ValueError:
            sell_target = None

        try:
            buy_target = float(self.autobuyprice.get()) if self.autobuyprice.get().strip() else None
        except ValueError:
            buy_target = None

        # si ils ne sont pas des nombres on quite la fonction
        if sell_target is None and buy_target is None:
            #print("No auto buy/sell price")
            return

        # on trouve le stock selectioner
        stock = self.market.find_stock_by_long_name(self.selectedstock.get())

        # si il extiste pas on termine la fonction
        # sinon si le prix du stock est plus elever que le prix de vente automatique selectioner, on vend
        # sinon si le prix du stock est inferieur au prix d'achat automatique selectioner, on achete
        if not stock:
            return
        elif sell_target is not None and stock.price >= sell_target:
            if self.hosting:
                self.sell(self.username, stock.ticker, amount, True)
            else:
                self.database.sendAsClient(f"/sell {stock.ticker} {amount}")

        elif buy_target is not None and stock.price <= buy_target:
            if self.hosting:
                self.buy(self.username, stock.ticker, amount, True)
            else:
                self.database.sendAsClient(f"/buy {stock.ticker} {amount}")

        # on appele le callback de refresh si il est bien definie
        if self.autobuyrefresh:
            self.autobuyrefresh()

    def tick(self):
        if self.hosting:
            self.iteration += 1

            if self.iteration % self.bank.mandatory_payment_interval == 0:
                for player_id in list(self.bank.player_loans):
                    self.bank.update_loans(player_id)

                self.bank.update_bank_stock()

            self.database.set("bank_state", {
                "stock_value": self.bank.stock_value,
                "stock_change_percent": self.bank.stock_change_percent,
                "stock_history": self.bank.stock_history,
                "player_loans": self.bank.player_loans
                })

            bank_state = self.database.get("bank_state")

            played_event = self.eventer.update(
                current_iteration=self.iteration, check_interval=10, market=self.market
            )

            if self.eventer.event_list:
                next_event = self.eventer.event_list[0]
                self.database.set(
                    "next_event",
                    {
                        "headline": next_event["headline"],
                        "scope": next_event["scope"],
                        "play_probability": next_event["play_probability"],
                    },
                )

            self.userbase.update(
                market=self.market, active_event=played_event, eventer=self.eventer
            )

            self.market.update()
            if self.needSnapshot:
                self.needSnapshot = False
                self.database.set(
                    "market",
                    {
                        "id": time.time(),
                        "iteration": self.iteration,
                        "stocks": self.market.snapshot(),
                    },
                )
            else:
                self.database.set(
                    "tick",
                    {
                        "iteration": self.iteration,
                        "prices": {t: s.price for t, s in self.market.stocks.items()},
                    },
                )
                
            self.process_auto_trade()
            self.record_networth()
        else:
            snap = self.database.get("market")
            if snap and snap.get("id") != self.snapshot_id:
                self.market = Market(len(snap["stocks"]))
                self.market.load_snapshot(snap["stocks"])
                self.snapshot_id = snap["id"]
                self.iteration = snap["iteration"]
                if self.onMarketLoaded:
                    self.onMarketLoaded()

            bank_state = self.database.get("bank_state")
            if bank_state:
                try:
                    stock_value = float(bank_state.get("stock_value", self.bank.stock_value))
                    stock_change = float(
                        bank_state.get("stock_change_percent", self.bank.stock_change_percent)
                    )
                except (TypeError, ValueError):
                    stock_value = self.bank.stock_value
                    stock_change = self.bank.stock_change_percent

                if math.isfinite(stock_value) and stock_value > 0:
                    self.bank.stock_value = stock_value
                if math.isfinite(stock_change):
                    self.bank.stock_change_percent = stock_change

                history = bank_state.get("stock_history")
                if isinstance(history, list) and history:
                    self.bank.stock_history = [
                        float(value) for value in history
                        if isinstance(value, (int, float))
                        and not isinstance(value, bool)
                        and math.isfinite(float(value))
                        and float(value) > 0
                    ][-240:]
                saved_loans = bank_state.get("player_loans")
                if isinstance(saved_loans, dict):
                    self.bank.player_loans = saved_loans
            
            td = self.database.get("tick")
            if td and td.get("iteration", 0) > self.iteration and self.market:
                self.iteration = td["iteration"]
                self.market.apply_tick(td["prices"])

            self.process_auto_trade()
            self.record_networth()
