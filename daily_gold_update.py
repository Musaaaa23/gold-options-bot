import os
from datetime import datetime, timezone
import requests
import yfinance as yf


def round_to_5(val: float) -> int:
    return int(round(val / 5.0) * 5)


def main():
    token = os.environ["TG_TOKEN"].strip()
    chat_id = os.environ["TG_CHAT_ID"].strip()

    # 1. Fetch Gold Futures (GC=F) for price, settlement, and volume
    gc_hist = yf.Ticker("GC=F").history(period="2mo", interval="1d")
    if gc_hist.empty:
        raise RuntimeError("Failed to fetch GC=F futures data")

    gc_price = float(gc_hist["Close"].iloc[-1])
    gc_prev_settle = float(gc_hist["Close"].iloc[-2]) if len(gc_hist) >= 2 else gc_price
    gc_vol = float(gc_hist["Volume"].iloc[-1])
    gc_vol_avg = float(gc_hist["Volume"].tail(20).mean())
    vol_ratio = (gc_vol / gc_vol_avg) if gc_vol_avg > 0 else 1.0

    # 2. Fetch GLD ETF price & options chain as free institutional proxy
    gld = yf.Ticker("GLD")
    gld_hist = gld.history(period="5d", interval="1d")
    if gld_hist.empty or not gld.options:
        raise RuntimeError("Failed to fetch GLD price or options")

    gld_price = float(gld_hist["Close"].iloc[-1])
    ratio = gc_price / gld_price
    today = datetime.now(timezone.utc).date()

    short_calls, short_puts = {}, {}
    month_calls, month_puts = {}, {}

    # Check up to first 8 expirations
    for exp_str in gld.options[:8]:
        exp_date = datetime.strptime(exp_str, "%Y-%m-%d").date()
        dte = (exp_date - today).days
        if dte < 0 or dte > 65:
            continue

        chain = gld.option_chain(exp_str)

        # Process Calls
        calls = chain.calls.fillna(0)
        for row in calls.itertuples():
            strike_gc = round_to_5(float(row.strike) * ratio)
            if abs(strike_gc - gc_price) > 250:
                continue
            oi = float(row.openInterest)
            vol = float(row.volume)
            if dte <= 14:
                score = vol * 1.5 + oi * 0.5
                short_calls[strike_gc] = short_calls.get(strike_gc, 0.0) + score
            else:
                month_calls[strike_gc] = month_calls.get(strike_gc, 0.0) + oi

        # Process Puts
        puts = chain.puts.fillna(0)
        for row in puts.itertuples():
            strike_gc = round_to_5(float(row.strike) * ratio)
            if abs(strike_gc - gc_price) > 250:
                continue
            oi = float(row.openInterest)
            vol = float(row.volume)
            if dte <= 14:
                score = vol * 1.5 + oi * 0.5
                short_puts[strike_gc] = short_puts.get(strike_gc, 0.0) + score
            else:
                month_puts[strike_gc] = month_puts.get(strike_gc, 0.0) + oi

    # Fallback if no monthly expirations matched
    if not month_calls:
        month_calls = short_calls
    if not month_puts:
        month_puts = short_puts

    top_sc = sorted(short_calls, key=short_calls.get, reverse=True)[:3]
    top_sp = sorted(short_puts, key=short_puts.get, reverse=True)[:3]
    top_mc = sorted(month_calls, key=month_calls.get, reverse=True)[:3]
    top_mp = sorted(month_puts, key=month_puts.get, reverse=True)[:3]

    str_strong_call = ", ".join(str(x) for x in top_mc) or str(round_to_5(gc_price + 50))
    str_strong_put  = ", ".join(str(x) for x in top_mp) or str(round_to_5(gc_price - 50))
    str_med_call    = ", ".join(str(x) for x in top_sc) or str(round_to_5(gc_price + 25))
    str_med_put     = ", ".join(str(x) for x in top_sp) or str(round_to_5(gc_price - 25))

    vol_status = "مرتفعة ✅" if vol_ratio >= 0.9 else "ضعيفة ⚠️"
    settle_bias = "فوق التسوية (ميل صاعد)" if gc_price >= gc_prev_settle else "تحت التسوية (ميل هابط)"

    msg = (
        f"☀️ التحديث اليومي لمستويات الذهب (تلقائي)\n"
        f"📅 التاريخ: {today}\n"
        f"💰 سعر Futures (GC): {gc_price:.1f}\n"
        f"⚖️ تسوية أمس: {gc_prev_settle:.1f} ({settle_bias})\n"
        f"📊 سيولة Futures: {vol_ratio:.2f}x ({vol_status})\n\n"
        f"📋 انسخ هذه الأسطر في مؤشر CME Gold Pro v3:\n"
        f"🔴 Strong Call: {str_strong_call}\n"
        f"🟢 Strong Put: {str_strong_put}\n"
        f"🟠 Med Call: {str_med_call}\n"
        f"🔵 Med Put: {str_med_put}"
    )

    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": msg},
        timeout=20,
    )
    resp.raise_for_status()
    print("Sent daily Gold update to Telegram successfully!")


if __name__ == "__main__":
    main()
