//+------------------------------------------------------------------+
//| IFVG_Bot.mq5                                                      |
//| Mechanical version of "IFVG Stratejisi ama 2026 sürüm" (YouTube,  |
//| Ekin Yüzbaşıoğlu), exactly as tested in                           |
//| research/scalp/PREREGISTRATION_IFVG.md of                         |
//| github.com/TheWolfOfBist/bistwolfie-trading-strategy-backtester   |
//|                                                                   |
//| Research result (2015-2026, after costs): no reliable edge.       |
//| This EA is meant for DEMO accounts, to watch the rules live.      |
//| Not investment advice.                                            |
//+------------------------------------------------------------------+
#property copyright "Mert Altunbay (TheWolfOfBist)"
#property link      "https://github.com/TheWolfOfBist/bistwolfie-trading-strategy-backtester"
#property version   "1.00"

#include <Trade/Trade.mqh>

//--- strategy
input group "Strategy (as tested)"
input int    InpIFVGCount        = 2;      // Enter on the Nth inverted FVG after the sweep (video 2026: 2)
input bool   InpUseEMA           = true;   // Require the entry close beyond EMA50 (M15)
input int    InpEMAPeriod        = 50;     // EMA period
input double InpTargetR          = 2.0;    // Take profit, in R
input double InpBreakevenR       = 1.0;    // Move stop to entry at +R (0 = off)
input int    InpFVGLookback      = 32;     // FVGs counted from this many M15 bars before the sweep
input int    InpEntryWindowBars  = 16;     // Max M15 bars from sweep to entry

//--- sessions (New York time)
input group "Sessions (New York time)"
input int    InpSweepFromHour    = 2;      // Sweep allowed from (NY hour)
input int    InpSweepToHour      = 11;     // Sweep allowed until (NY hour, exclusive)
input int    InpLastEntryHour    = 12;     // No new entries from (NY hour)
input int    InpFlatHour         = 16;     // Close everything at (NY hour)

//--- risk
input group "Risk"
input double InpRiskPct          = 0.5;    // Risk per trade, % of balance
input double InpCostPips         = 1.3;    // Assumed round-trip cost in pips (skip stops < 2x cost)
input double InpPipSize          = 0;      // Pip size (0 = auto: FX 0.0001/0.01, gold 0.1, indices 1)
input double InpMaxSpreadPips    = 3.0;    // Skip entry if spread is wider (pips)
input int    InpMaxTradesPerDay  = 1;      // Max trades per NY trading day
input double InpMaxDailyLossPct  = 2.0;    // Stop for the day after this loss, % of balance
input bool   InpAllowRealAccount = false;  // Allow trading on a REAL account (default: demo only)
input long   InpMagic            = 260218; // Magic number

//--- time
input group "Broker time"
input int    InpTesterNYOffset   = 7;      // Strategy Tester only: server time = New York + this many hours

//--- notifications and log
input group "Notifications"
input string InpTelegramToken    = "";     // Telegram bot token (optional)
input string InpTelegramChatId   = "";     // Telegram chat id (optional)
input bool   InpWriteCSV         = true;   // Log closed trades to MQL5/Files/IFVG_trades.csv
input bool   InpShowPanel        = true;   // On-chart panel

//+------------------------------------------------------------------+
struct FVG { int k; double edge; bool inv; };

CTrade   trade;
int      emaHandle   = INVALID_HANDLE;
datetime lastBarTime = 0;
bool     tradingOn   = true;
double   pip         = 0.0;
string   PFX         = "IFVG_";
// today's diagnostics for the panel
double   lvPDH = 0, lvPDL = 0, lvPWH = 0, lvPWL = 0;
string   sweepInfo   = "-";
string   lastSignal  = "-";
int      stoppedDay  = -1;     // trading day stopped by the daily loss limit

//+------------------------------------------------------------------+
//| time helpers                                                     |
//+------------------------------------------------------------------+
int ServerToGMTSeconds()
{
   if(MQLInfoInteger(MQL_TESTER)) return 0;   // handled by InpTesterNYOffset
   long d = (long)TimeTradeServer() - (long)TimeGMT();
   return (int)(MathRound(d / 1800.0) * 1800);
}

datetime NthSunday(int year, int month, int n)
{
   MqlDateTime t; ZeroMemory(t);
   t.year = year; t.mon = month; t.day = 1;
   datetime d = StructToTime(t);
   MqlDateTime x; TimeToStruct(d, x);
   int first = (7 - x.day_of_week) % 7;         // days until the first Sunday
   return d + (first + 7 * (n - 1)) * 86400;
}

bool IsUSDaylight(datetime gmt)
{
   MqlDateTime t; TimeToStruct(gmt, t);
   datetime start = NthSunday(t.year, 3, 2) + 7 * 3600;   // 02:00 EST = 07:00 GMT
   datetime end   = NthSunday(t.year, 11, 1) + 6 * 3600;  // 02:00 EDT = 06:00 GMT
   return gmt >= start && gmt < end;
}

datetime ToNY(datetime server)
{
   if(MQLInfoInteger(MQL_TESTER)) return server - InpTesterNYOffset * 3600;
   datetime gmt = server - ServerToGMTSeconds();
   return gmt - (IsUSDaylight(gmt) ? 4 : 5) * 3600;
}

int NYMinute(datetime ny)  { return (int)(((long)ny % 86400) / 60); }
int TradingDay(datetime ny){ return (int)(((long)ny + 7 * 3600) / 86400); }   // 17:00 NY rollover
int WeekStart(int tday)    { return tday - (tday + 3) % 7; }             // Monday-based

//+------------------------------------------------------------------+
double PipSize()
{
   if(InpPipSize > 0) return InpPipSize;
   int dg = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(StringFind(_Symbol, "XAU") >= 0 || StringFind(_Symbol, "GOLD") >= 0) return 0.1;   // gold: $0.10
   bool fx = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_CALC_MODE) == SYMBOL_CALC_MODE_FOREX
          || SymbolInfoInteger(_Symbol, SYMBOL_TRADE_CALC_MODE) == SYMBOL_CALC_MODE_FOREX_NO_LEVERAGE;
   if(fx) return (dg == 5 || dg == 3) ? pt * 10 : pt;                                     // 0.0001 / 0.01 (JPY)
   return 1.0;                                                                              // indices: 1 point
}

bool IsRealAccount()
{
   return AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_REAL;
}

bool CanTrade()
{
   if(!tradingOn) return false;
   if(IsRealAccount() && !InpAllowRealAccount) return false;
   return true;
}

//+------------------------------------------------------------------+
int OnInit()
{
   pip = PipSize();
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(30);
   emaHandle = iMA(_Symbol, PERIOD_M15, InpEMAPeriod, 0, MODE_EMA, PRICE_CLOSE);
   if(emaHandle == INVALID_HANDLE) { Print("EMA handle failed"); return INIT_FAILED; }
   EventSetTimer(1);
   if(InpShowPanel) CreatePanel();
   if(IsRealAccount() && !InpAllowRealAccount)
      Print("IFVG Bot: REAL account detected, trading disabled (demo only). Panel and signals still run.");
   Notify(StringFormat("IFVG Bot started on %s (%s account)", _Symbol, IsRealAccount() ? "REAL" : "DEMO"));
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   if(emaHandle != INVALID_HANDLE) IndicatorRelease(emaHandle);
   ObjectsDeleteAll(0, PFX);
   Comment("");
}

//+------------------------------------------------------------------+
void OnTick()
{
   ManagePositions();
   datetime t = iTime(_Symbol, PERIOD_M15, 0);
   if(t != 0 && t != lastBarTime)
   {
      lastBarTime = t;
      OnNewM15Bar();
   }
}

void OnTimer()
{
   ManagePositions();
   if(InpShowPanel) UpdatePanel();
}

//+------------------------------------------------------------------+
//| key levels: previous NY trading day / week high and low          |
//+------------------------------------------------------------------+
void ComputeLevels(const MqlRates &r[], int n, int today)
{
   int prevDay = -1;
   for(int i = n - 1; i >= 0; i--)
   {
      int d = TradingDay(ToNY(r[i].time));
      if(d < today) { prevDay = d; break; }
   }
   int wkNow = WeekStart(today), wkPrev = -1;
   for(int i = n - 1; i >= 0; i--)
   {
      int w = WeekStart(TradingDay(ToNY(r[i].time)));
      if(w < wkNow) { wkPrev = w; break; }
   }
   lvPDH = -DBL_MAX; lvPDL = DBL_MAX; lvPWH = -DBL_MAX; lvPWL = DBL_MAX;
   for(int i = 0; i < n; i++)
   {
      int d = TradingDay(ToNY(r[i].time));
      if(d == prevDay) { lvPDH = MathMax(lvPDH, r[i].high); lvPDL = MathMin(lvPDL, r[i].low); }
      if(WeekStart(d) == wkPrev) { lvPWH = MathMax(lvPWH, r[i].high); lvPWL = MathMin(lvPWL, r[i].low); }
   }
   if(lvPDH == -DBL_MAX) lvPDH = 0;
   if(lvPDL == DBL_MAX)  lvPDL = 0;
   if(lvPWH == -DBL_MAX) lvPWH = 0;
   if(lvPWL == DBL_MAX)  lvPWL = 0;
}

//+------------------------------------------------------------------+
//| signal: replays today's M15 bars with the tested rules           |
//| returns the bar index of today's signal (-1 if none)             |
//+------------------------------------------------------------------+
int FindSignal(const MqlRates &r[], const double &ema[], int n, int a, int &sideOut, double &stopOut)
{
   double lvHi = MathMin(lvPDH > 0 ? lvPDH : DBL_MAX, lvPWH > 0 ? lvPWH : DBL_MAX);
   double lvLo = MathMax(lvPDL, lvPWL);
   bool swept[2] = {false, false};   // [0] short side (high swept), [1] long side
   string info = "";
   for(int s = a; s < n; s++)
   {
      int hm = NYMinute(ToNY(r[s].time));
      if(hm < InpSweepFromHour * 60 || hm >= InpSweepToHour * 60) continue;
      for(int si = 0; si < 2; si++)
      {
         int side = (si == 0) ? -1 : 1;
         if(swept[si]) continue;
         if(side == -1 && !(lvHi < DBL_MAX && r[s].high > lvHi)) continue;
         if(side ==  1 && !(lvLo > 0 && r[s].low < lvLo)) continue;
         swept[si] = true;
         info += (side == -1 ? "high swept " : "low swept ") + TimeToString(ToNY(r[s].time), TIME_MINUTES) + " NY; ";
         // FVGs against the trade
         FVG f[]; int nf = 0;
         int lo = MathMax(s - InpFVGLookback, 2);
         int hi = MathMin(s + InpEntryWindowBars + 1, n);
         for(int k = lo; k < hi; k++)
         {
            if(side == -1 && r[k].low > r[k - 2].high)
            { ArrayResize(f, nf + 1); f[nf].k = k; f[nf].edge = r[k - 2].high; f[nf].inv = false; nf++; }
            if(side ==  1 && r[k].high < r[k - 2].low)
            { ArrayResize(f, nf + 1); f[nf].k = k; f[nf].edge = r[k - 2].low; f[nf].inv = false; nf++; }
         }
         for(int q = 0; q < nf; q++)          // already inverted before the sweep -> ignore
            if(f[q].k < s)
               for(int u = f[q].k + 1; u < s; u++)
                  if((side == -1 && r[u].close < f[q].edge) || (side == 1 && r[u].close > f[q].edge)) { f[q].inv = true; break; }
         int count = 0;
         for(int j = s; j < MathMin(s + InpEntryWindowBars + 1, n); j++)
         {
            if(NYMinute(ToNY(r[j].time)) >= InpLastEntryHour * 60) break;
            int made = 0;
            for(int q = 0; q < nf; q++)
            {
               if(f[q].inv || f[q].k >= j) continue;
               if((side == -1 && r[j].close < f[q].edge) || (side == 1 && r[j].close > f[q].edge)) { f[q].inv = true; made++; }
            }
            if(made == 0) continue;
            int before = count; count += made;
            if(before < InpIFVGCount && InpIFVGCount <= count)
            {
               bool emaOk = (side == -1) ? (r[j].close < ema[j]) : (r[j].close > ema[j]);
               if(InpUseEMA && !emaOk) { info += "IFVG#" + IntegerToString(InpIFVGCount) + " failed EMA; "; break; }
               double stop = (side == -1) ? -DBL_MAX : DBL_MAX;
               for(int u = s; u <= j; u++)
               {
                  double bTop = MathMax(r[u].open, r[u].close), bBot = MathMin(r[u].open, r[u].close);
                  stop = (side == -1) ? MathMax(stop, bTop) : MathMin(stop, bBot);
               }
               sideOut = side; stopOut = stop;
               sweepInfo = info + "signal " + (side == -1 ? "SHORT" : "LONG");
               return j;
            }
         }
         info += "IFVGs: " + IntegerToString(count) + "/" + IntegerToString(InpIFVGCount) + "; ";
      }
   }
   sweepInfo = (info == "") ? "no key level swept yet" : info;
   return -1;
}

//+------------------------------------------------------------------+
void OnNewM15Bar()
{
   MqlRates r[]; double ema[];
   ArraySetAsSeries(r, false); ArraySetAsSeries(ema, false);
   int n = CopyRates(_Symbol, PERIOD_M15, 1, 3000, r);          // closed bars only
   if(n < 200 || CopyBuffer(emaHandle, 0, 1, n, ema) != n) return;
   datetime nyLast = ToNY(r[n - 1].time);
   int today = TradingDay(nyLast);
   ComputeLevels(r, n, today);
   DrawLevels();
   int a = n - 1;
   while(a > 0 && TradingDay(ToNY(r[a - 1].time)) == today) a--;
   int side = 0; double stop = 0;
   int j = FindSignal(r, ema, n, a, side, stop);
   if(j < 0) return;
   lastSignal = StringFormat("%s at %s NY", side == -1 ? "SHORT" : "LONG", TimeToString(ToNY(r[j].time), TIME_MINUTES));
   if(j != n - 1) return;                                        // signal was earlier today (handled or missed)
   TryEnter(side, stop, today);
}

//+------------------------------------------------------------------+
int TradesToday(int today)
{
   int c = 0;
   HistorySelect(TimeCurrent() - 3 * 86400, TimeCurrent() + 60);
   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
   {
      ulong d = HistoryDealGetTicket(i);
      if(HistoryDealGetInteger(d, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetString(d, DEAL_SYMBOL) != _Symbol) continue;
      if(HistoryDealGetInteger(d, DEAL_ENTRY) != DEAL_ENTRY_IN) continue;
      if(TradingDay(ToNY((datetime)HistoryDealGetInteger(d, DEAL_TIME))) == today) c++;
   }
   return c;
}

double ClosedPLToday(int today)
{
   double pl = 0;
   HistorySelect(TimeCurrent() - 3 * 86400, TimeCurrent() + 60);
   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
   {
      ulong d = HistoryDealGetTicket(i);
      if(HistoryDealGetInteger(d, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetInteger(d, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      if(TradingDay(ToNY((datetime)HistoryDealGetInteger(d, DEAL_TIME))) != today) continue;
      pl += HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP) + HistoryDealGetDouble(d, DEAL_COMMISSION);
   }
   return pl;
}

double LotsForRisk(double riskPrice)
{
   double money = AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPct / 100.0;
   double tv = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   double ts = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(tv <= 0 || ts <= 0 || riskPrice <= 0) return 0;
   double lots = money / (riskPrice / ts * tv);
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), vmax = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   lots = MathFloor(lots / step) * step;
   if(lots < vmin) return 0;                                     // risk too small for the minimum lot: skip
   return MathMin(lots, vmax);
}

void TryEnter(int side, double stop, int today)
{
   string why = "";
   if(!CanTrade()) why = tradingOn ? "real account (demo only)" : "bot stopped from the panel";
   else if(stoppedDay == today) why = "daily loss limit reached";
   else if(TradesToday(today) >= InpMaxTradesPerDay) why = "max trades for today";
   else if(PositionSelectByMagic()) why = "position already open";
   if(why != "") { Print("Signal skipped: ", why); Notify("Signal " + (side == -1 ? "SHORT" : "LONG") + " skipped: " + why); return; }

   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK), bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double spreadPips = (ask - bid) / pip;
   if(spreadPips > InpMaxSpreadPips) { Notify(StringFormat("Signal skipped: spread %.1f pips", spreadPips)); return; }
   double entry = (side == 1) ? ask : bid;
   double risk = (side == 1) ? entry - stop : stop - entry;
   if(risk <= 2 * InpCostPips * pip) { Notify(StringFormat("Signal skipped: stop %.1f pips is too tight", risk / pip)); return; }
   double tp = entry + side * InpTargetR * risk;
   double lots = LotsForRisk(risk);
   if(lots <= 0) { Notify("Signal skipped: position size below the minimum lot"); return; }
   int dg = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   stop = NormalizeDouble(stop, dg); tp = NormalizeDouble(tp, dg);
   string cmt = "IFVG R=" + DoubleToString(risk, dg);
   bool ok = (side == 1) ? trade.Buy(lots, _Symbol, 0, stop, tp, cmt) : trade.Sell(lots, _Symbol, 0, stop, tp, cmt);
   if(ok)
   {
      Notify(StringFormat("%s %s %.2f lots @ %s | SL %s | TP %s (%.1fR) | risk %.1f pips",
                          side == 1 ? "🟢 LONG" : "🔴 SHORT", _Symbol, lots, DoubleToString(entry, dg),
                          DoubleToString(stop, dg), DoubleToString(tp, dg), InpTargetR, risk / pip));
      DrawEntry(side, entry);
   }
   else Notify("Order failed: " + trade.ResultRetcodeDescription());
}

bool PositionSelectByMagic()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(PositionGetInteger(POSITION_MAGIC) == InpMagic && PositionGetString(POSITION_SYMBOL) == _Symbol) return true;
   }
   return false;
}

double RiskFromComment(string c)
{
   int p = StringFind(c, "R=");
   return (p >= 0) ? StringToDouble(StringSubstr(c, p + 2)) : 0;
}

//+------------------------------------------------------------------+
//| breakeven, flat time and daily loss limit                        |
//+------------------------------------------------------------------+
void ManagePositions()
{
   datetime ny = ToNY(TimeTradeServer());
   int today = TradingDay(ny);
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      long type = PositionGetInteger(POSITION_TYPE);
      double open = PositionGetDouble(POSITION_PRICE_OPEN), sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      double risk = RiskFromComment(PositionGetString(POSITION_COMMENT));
      if(risk <= 0 && sl > 0 && ((type == POSITION_TYPE_BUY && sl < open) || (type == POSITION_TYPE_SELL && sl > open)))
         risk = MathAbs(open - sl);                       // broker removed the comment: use the initial stop
      double px = (type == POSITION_TYPE_BUY) ? SymbolInfoDouble(_Symbol, SYMBOL_BID) : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      // flat at InpFlatHour NY
      if(NYMinute(ny) >= InpFlatHour * 60 && NYMinute(ny) < InpFlatHour * 60 + 60)
      {
         if(trade.PositionClose(t)) Notify(StringFormat("⏱ %s closed at %d:00 NY (time exit)", _Symbol, InpFlatHour));
         continue;
      }
      // breakeven
      if(InpBreakevenR > 0 && risk > 0)
      {
         bool reached = (type == POSITION_TYPE_BUY) ? (px >= open + InpBreakevenR * risk) : (px <= open - InpBreakevenR * risk);
         bool notYet  = (type == POSITION_TYPE_BUY) ? (sl < open) : (sl > open || sl == 0);
         if(reached && notYet && trade.PositionModify(t, open, tp))
            Notify(StringFormat("🔒 %s stop moved to breakeven at +%.1fR", _Symbol, InpBreakevenR));
      }
   }
   // daily loss limit (closed + floating)
   if(stoppedDay != today)
   {
      double floating = 0;
      for(int i = PositionsTotal() - 1; i >= 0; i--)
      {
         ulong t = PositionGetTicket(i);
         if(PositionGetInteger(POSITION_MAGIC) == InpMagic) floating += PositionGetDouble(POSITION_PROFIT);
      }
      double limit = -AccountInfoDouble(ACCOUNT_BALANCE) * InpMaxDailyLossPct / 100.0;
      if(ClosedPLToday(today) + floating <= limit)
      {
         stoppedDay = today;
         for(int i = PositionsTotal() - 1; i >= 0; i--)
         {
            ulong t = PositionGetTicket(i);
            if(PositionGetInteger(POSITION_MAGIC) == InpMagic) trade.PositionClose(t);
         }
         Notify("⛔ Daily loss limit reached: trading stopped until the next NY day");
      }
   }
}

//+------------------------------------------------------------------+
//| closed trades: R result, notification, CSV log                   |
//+------------------------------------------------------------------+
void OnTradeTransaction(const MqlTradeTransaction &tr, const MqlTradeRequest &rq, const MqlTradeResult &rs)
{
   if(tr.type != TRADE_TRANSACTION_DEAL_ADD) return;
   if(!HistoryDealSelect(tr.deal)) return;
   if(HistoryDealGetInteger(tr.deal, DEAL_MAGIC) != InpMagic) return;
   if(HistoryDealGetInteger(tr.deal, DEAL_ENTRY) != DEAL_ENTRY_OUT) return;
   double profit = HistoryDealGetDouble(tr.deal, DEAL_PROFIT) + HistoryDealGetDouble(tr.deal, DEAL_SWAP)
                 + HistoryDealGetDouble(tr.deal, DEAL_COMMISSION);
   long posId = HistoryDealGetInteger(tr.deal, DEAL_POSITION_ID);
   double riskPrice = 0, entry = 0, lots = 0; datetime tIn = 0; long typeIn = 0;
   if(HistorySelectByPosition(posId))
      for(int i = 0; i < HistoryDealsTotal(); i++)
      {
         ulong d = HistoryDealGetTicket(i);
         if(HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_IN)
         {
            riskPrice = RiskFromComment(HistoryDealGetString(d, DEAL_COMMENT));
            entry = HistoryDealGetDouble(d, DEAL_PRICE); lots = HistoryDealGetDouble(d, DEAL_VOLUME);
            ulong ord = (ulong)HistoryDealGetInteger(d, DEAL_ORDER);
            if(riskPrice <= 0 && HistoryOrderSelect(ord) && HistoryOrderGetDouble(ord, ORDER_SL) > 0)
               riskPrice = MathAbs(entry - HistoryOrderGetDouble(ord, ORDER_SL));   // initial stop from the order
            tIn = (datetime)HistoryDealGetInteger(d, DEAL_TIME); typeIn = HistoryDealGetInteger(d, DEAL_TYPE);
         }
      }
   double tv = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE), ts = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double riskMoney = (ts > 0) ? riskPrice / ts * tv * lots : 0;
   double R = (riskMoney > 0) ? profit / riskMoney : 0;
   double exitPx = HistoryDealGetDouble(tr.deal, DEAL_PRICE);
   Notify(StringFormat("%s %s closed: %+.2f %s (%+.2fR)", R >= 0 ? "✅" : "❌", _Symbol, profit,
                       AccountInfoString(ACCOUNT_CURRENCY), R));
   if(InpWriteCSV)
   {
      int fh = FileOpen("IFVG_trades.csv", FILE_READ | FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
      if(fh != INVALID_HANDLE)
      {
         if(FileSize(fh) == 0)
            FileWrite(fh, "open_time_ny", "close_time_ny", "symbol", "side", "lots", "entry", "exit", "risk_price", "profit", "R", "account");
         FileSeek(fh, 0, SEEK_END);
         FileWrite(fh, TimeToString(ToNY(tIn)), TimeToString(ToNY((datetime)HistoryDealGetInteger(tr.deal, DEAL_TIME))),
                   _Symbol, typeIn == DEAL_TYPE_BUY ? "long" : "short", DoubleToString(lots, 2),
                   DoubleToString(entry, _Digits), DoubleToString(exitPx, _Digits), DoubleToString(riskPrice, _Digits),
                   DoubleToString(profit, 2), DoubleToString(R, 3), IsRealAccount() ? "real" : "demo");
         FileClose(fh);
      }
   }
}

//+------------------------------------------------------------------+
//| statistics of all closed bot trades (for the panel)              |
//+------------------------------------------------------------------+
void BotStats(int &n, int &wins, double &totalPL, double &sumR, double &todayPL)
{
   n = 0; wins = 0; totalPL = 0; sumR = 0; todayPL = 0;
   int today = TradingDay(ToNY(TimeTradeServer()));
   HistorySelect(0, TimeCurrent() + 60);
   for(int i = 0; i < HistoryDealsTotal(); i++)
   {
      ulong d = HistoryDealGetTicket(i);
      if(HistoryDealGetInteger(d, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetString(d, DEAL_SYMBOL) != _Symbol) continue;
      if(HistoryDealGetInteger(d, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;
      double p = HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP) + HistoryDealGetDouble(d, DEAL_COMMISSION);
      n++; totalPL += p; if(p > 0) wins++;
      if(TradingDay(ToNY((datetime)HistoryDealGetInteger(d, DEAL_TIME))) == today) todayPL += p;
      double risk = AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPct / 100.0;   // approximate R for the summary
      if(risk > 0) sumR += p / risk;
   }
}

//+------------------------------------------------------------------+
//| panel                                                            |
//+------------------------------------------------------------------+
#define PANEL_X 12
#define PANEL_Y 24
#define PANEL_W 330
#define LINES   15

void Label(string name, int x, int y, string text, color c, int size = 9, string font = "Segoe UI")
{
   string n = PFX + name;
   if(ObjectFind(0, n) < 0)
   {
      ObjectCreate(0, n, OBJ_LABEL, 0, 0, 0);
      ObjectSetInteger(0, n, OBJPROP_CORNER, CORNER_LEFT_UPPER);
      ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
      ObjectSetInteger(0, n, OBJPROP_HIDDEN, true);
   }
   ObjectSetInteger(0, n, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, n, OBJPROP_YDISTANCE, y);
   ObjectSetString(0, n, OBJPROP_TEXT, text);
   ObjectSetString(0, n, OBJPROP_FONT, font);
   ObjectSetInteger(0, n, OBJPROP_FONTSIZE, size);
   ObjectSetInteger(0, n, OBJPROP_COLOR, c);
}

void CreatePanel()
{
   string bg = PFX + "bg";
   ObjectCreate(0, bg, OBJ_RECTANGLE_LABEL, 0, 0, 0);
   ObjectSetInteger(0, bg, OBJPROP_XDISTANCE, PANEL_X);
   ObjectSetInteger(0, bg, OBJPROP_YDISTANCE, PANEL_Y);
   ObjectSetInteger(0, bg, OBJPROP_XSIZE, PANEL_W);
   ObjectSetInteger(0, bg, OBJPROP_YSIZE, 36 + LINES * 18 + 44);
   ObjectSetInteger(0, bg, OBJPROP_BGCOLOR, C'0,0,0');
   ObjectSetInteger(0, bg, OBJPROP_BORDER_TYPE, BORDER_FLAT);
   ObjectSetInteger(0, bg, OBJPROP_COLOR, C'159,232,112');
   ObjectSetInteger(0, bg, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, bg, OBJPROP_HIDDEN, true);
   string b = PFX + "btn";
   ObjectCreate(0, b, OBJ_BUTTON, 0, 0, 0);
   ObjectSetInteger(0, b, OBJPROP_XDISTANCE, PANEL_X + 12);
   ObjectSetInteger(0, b, OBJPROP_YDISTANCE, PANEL_Y + 36 + LINES * 18 + 6);
   ObjectSetInteger(0, b, OBJPROP_XSIZE, PANEL_W - 24);
   ObjectSetInteger(0, b, OBJPROP_YSIZE, 28);
   ObjectSetInteger(0, b, OBJPROP_FONTSIZE, 10);
   ObjectSetInteger(0, b, OBJPROP_HIDDEN, true);
   UpdatePanel();
}

void UpdatePanel()
{
   datetime ny = ToNY(TimeTradeServer());
   int hm = NYMinute(ny);
   string session = (hm >= InpSweepFromHour * 60 && hm < InpSweepToHour * 60) ? "killzone: looking for sweeps"
                  : (hm < InpLastEntryHour * 60 && hm >= InpSweepToHour * 60) ? "entries only (no new sweeps)"
                  : "outside trading hours";
   string state; color sc;
   if(IsRealAccount() && !InpAllowRealAccount) { state = "REAL ACCOUNT: trading off (demo only)"; sc = clrOrangeRed; }
   else if(!tradingOn) { state = "STOPPED from panel"; sc = clrOrangeRed; }
   else if(stoppedDay == TradingDay(ny)) { state = "DAILY LOSS LIMIT: off until tomorrow"; sc = clrOrangeRed; }
   else { state = "ACTIVE"; sc = C'159,232,112'; }

   int n, wins; double totalPL, sumR, todayPL;
   BotStats(n, wins, totalPL, sumR, todayPL);
   string pos = "none"; double floatPL = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      floatPL = PositionGetDouble(POSITION_PROFIT);
      double risk = RiskFromComment(PositionGetString(POSITION_COMMENT));
      double open = PositionGetDouble(POSITION_PRICE_OPEN);
      long type = PositionGetInteger(POSITION_TYPE);
      double px = (type == POSITION_TYPE_BUY) ? SymbolInfoDouble(_Symbol, SYMBOL_BID) : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double r = (risk > 0) ? ((type == POSITION_TYPE_BUY) ? px - open : open - px) / risk : 0;
      pos = StringFormat("%s %.2f lots  %+.2fR", type == POSITION_TYPE_BUY ? "LONG" : "SHORT", PositionGetDouble(POSITION_VOLUME), r);
   }
   string cur = AccountInfoString(ACCOUNT_CURRENCY);
   int dg = _Digits, x = PANEL_X + 12, y = PANEL_Y + 10;
   Label("t0", x, y, "IFVG Bot  ·  " + _Symbol, C'159,232,112', 12, "Segoe UI Semibold");  y += 26;
   Label("t1", x, y, "Status: " + state, sc);                                             y += 18;
   Label("t2", x, y, "New York " + TimeToString(ny, TIME_MINUTES) + "  ·  " + session, clrWhite); y += 18;
   Label("t3", x, y, "PDH " + DoubleToString(lvPDH, dg) + "   PDL " + DoubleToString(lvPDL, dg), clrSilver); y += 18;
   Label("t4", x, y, "PWH " + DoubleToString(lvPWH, dg) + "   PWL " + DoubleToString(lvPWL, dg), clrSilver); y += 18;
   Label("t5", x, y, "Today: " + StringSubstr(sweepInfo, 0, 52), clrWhite);                   y += 18;
   Label("t6", x, y, "        " + StringSubstr(sweepInfo, 52, 52), clrWhite);                  y += 18;
   Label("t7", x, y, "Last signal: " + lastSignal, clrWhite);                                  y += 18;
   Label("t8", x, y, "Open position: " + pos, clrWhite);                                       y += 18;
   Label("t9", x, y, StringFormat("Floating: %+.2f %s", floatPL, cur), floatPL >= 0 ? C'159,232,112' : clrTomato); y += 18;
   Label("t10", x, y, StringFormat("Today closed: %+.2f %s", todayPL, cur), todayPL >= 0 ? C'159,232,112' : clrTomato); y += 18;
   Label("t11", x, y, StringFormat("All bot trades: %d  ·  win rate %.0f%%", n, n > 0 ? 100.0 * wins / n : 0), clrWhite); y += 18;
   Label("t12", x, y, StringFormat("Total P/L: %+.2f %s  ·  ≈ %+.1fR", totalPL, cur, sumR), totalPL >= 0 ? C'159,232,112' : clrTomato); y += 18;
   Label("t13", x, y, StringFormat("Backtest expectation: ≈ 0R per trade (%s)", _Symbol), clrGray, 8); y += 18;
   Label("t14", x, y, StringFormat("Risk %.2f%%/trade · max loss %.1f%%/day · %s", InpRiskPct, InpMaxDailyLossPct,
                                   IsRealAccount() ? "REAL" : "DEMO"), clrGray, 8);
   string b = PFX + "btn";
   ObjectSetString(0, b, OBJPROP_TEXT, tradingOn ? "STOP BOT" : "START BOT");
   ObjectSetInteger(0, b, OBJPROP_BGCOLOR, tradingOn ? C'60,0,0' : C'22,51,0');
   ObjectSetInteger(0, b, OBJPROP_COLOR, clrWhite);
   ChartRedraw();
}

void OnChartEvent(const int id, const long &lparam, const double &dparam, const string &sparam)
{
   if(id == CHARTEVENT_OBJECT_CLICK && sparam == PFX + "btn")
   {
      tradingOn = !tradingOn;
      ObjectSetInteger(0, PFX + "btn", OBJPROP_STATE, false);
      Notify(tradingOn ? "▶️ Bot started from the panel" : "⏸ Bot stopped from the panel (open positions keep their SL/TP)");
      UpdatePanel();
   }
}

//+------------------------------------------------------------------+
//| chart drawings                                                   |
//+------------------------------------------------------------------+
void HLine(string name, double price, color c, string text)
{
   string n = PFX + name;
   if(price <= 0) { ObjectDelete(0, n); return; }
   if(ObjectFind(0, n) < 0) ObjectCreate(0, n, OBJ_HLINE, 0, 0, price);
   ObjectSetDouble(0, n, OBJPROP_PRICE, price);
   ObjectSetInteger(0, n, OBJPROP_COLOR, c);
   ObjectSetInteger(0, n, OBJPROP_STYLE, STYLE_DOT);
   ObjectSetString(0, n, OBJPROP_TEXT, text);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
}

void DrawLevels()
{
   HLine("pdh", lvPDH, clrDodgerBlue, "PDH");
   HLine("pdl", lvPDL, clrDodgerBlue, "PDL");
   HLine("pwh", lvPWH, clrMediumPurple, "PWH");
   HLine("pwl", lvPWL, clrMediumPurple, "PWL");
}

void DrawEntry(int side, double price)
{
   string n = PFX + "entry_" + TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES);
   ObjectCreate(0, n, side == 1 ? OBJ_ARROW_BUY : OBJ_ARROW_SELL, 0, TimeCurrent(), price);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
}

//+------------------------------------------------------------------+
//| Telegram (optional): add https://api.telegram.org to             |
//| Tools > Options > Expert Advisors > Allow WebRequest             |
//+------------------------------------------------------------------+
string UrlEncode(string s)
{
   uchar b[]; int n = StringToCharArray(s, b, 0, WHOLE_ARRAY, CP_UTF8) - 1;
   string out = "";
   for(int i = 0; i < n; i++)
   {
      uchar c = b[i];
      if((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~')
         out += CharToString(c);
      else out += StringFormat("%%%02X", c);
   }
   return out;
}

void Notify(string text)
{
   Print("IFVG Bot: ", text);
   if(InpTelegramToken == "" || InpTelegramChatId == "" || MQLInfoInteger(MQL_TESTER)) return;
   string url = "https://api.telegram.org/bot" + InpTelegramToken + "/sendMessage";
   string body = "chat_id=" + UrlEncode(InpTelegramChatId) + "&text=" + UrlEncode("[" + (IsRealAccount() ? "REAL" : "DEMO") + "] " + text);
   char data[], result[]; string headers;
   StringToCharArray(body, data, 0, StringLen(body), CP_UTF8);
   int code = WebRequest("POST", url, "Content-Type: application/x-www-form-urlencoded\r\n", 5000, data, result, headers);
   if(code == -1) Print("Telegram failed (", GetLastError(), "): allow https://api.telegram.org in Tools > Options > Expert Advisors");
}
//+------------------------------------------------------------------+
