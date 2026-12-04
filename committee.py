"""POZİSYON KOMİTESİ: Açık her pozisyon her dakika tartışılır.
Trader (momentum), Risk Ajanı (kârı koru / zararı kes), Kırmızı Takım (gürültü mü, haber ters mi)
oy verir; Yönetici en az 2 'kapat' oyu varsa pozisyonu o anki fiyattan kapatır.
Hedefe (TP) ulaşmak artık işlemi otomatik kapatmaz; kâr komite kararıyla alınır.
Sert stop (SL) güvenlik için yerinde kalır."""

FEE = 0.0005
MIN_HOLD_MIN = 3        # açıldıktan sonra en az 3 dk tartışma yok (komisyonla boşa dönmesin)
PROTECT_FROM = 5.0      # teminat getirisi en az +%5 olmuşsa kârı korumaya başla
GIVEBACK = 0.25         # zirvedeki kârın %25'i geri verildiyse Risk 'kapat' der
CUT_LOSS = -12.0        # teminatta -%12 ve trend aleyhteyse Risk 'kapat' der


def ema(xs, n):
    k, e = 2 / (n + 1), xs[0]
    for x in xs[1:]:
        e = x * k + e * (1 - k)
    return e


def margin_ret(p, price):
    m = price / p["price"] - 1
    d = m if p["action"] == "BUY" else -m
    return (d - 2 * FEE) * (p.get("leverage") or 1) * 100


def review(p, candles, sentiment, minutes_held):
    """candles: son ~30 adet 1 dk mum. Döner: (kapat_mı, gerekçe, mesajlar)"""
    closes = [c[4] for c in candles]
    if len(closes) < 22 or minutes_held < MIN_HOLD_MIN:
        return False, "", []
    sgn = 1 if p["action"] == "BUY" else -1
    price, lev = closes[-1], p.get("leverage") or 1
    g = margin_ret(p, price)
    peak = max(p.get("_peak", g), g)
    m5 = sgn * (closes[-1] / closes[-6] - 1) * 100
    m15 = sgn * (closes[-1] / closes[-16] - 1) * 100
    trend = sgn * (ema(closes[-21:], 9) - ema(closes[-21:], 21))
    noise = sum(abs(b / a - 1) for a, b in zip(closes[-16:-1], closes[-15:])) / 15 * lev * 100  # 1 dk'lık tipik oynama (teminat %)
    msgs = []

    # Trader: kısa vadeli momentum
    if m5 < 0 and m15 < 0 and trend < 0:
        t_vote = True
        msgs.append(("Trader", f"Son 5 ve 15 dakika aleyhimize ({m5:+.2f}% / {m15:+.2f}%), kısa ortalamalar da döndü. Bu hareket devam eder gibi: kapatalım."))
    elif m5 > 0 and trend > 0:
        t_vote = False
        msgs.append(("Trader", f"Momentum hâlâ bizden yana (5 dk {m5:+.2f}%). Devam."))
    else:
        t_vote = False
        msgs.append(("Trader", f"Karışık sinyal (5 dk {m5:+.2f}%, 15 dk {m15:+.2f}%). Şimdilik devam."))

    # Risk: kârı koru / zararı kes
    r_vote = False
    if peak >= PROTECT_FROM and g <= peak * (1 - GIVEBACK):
        r_vote = True
        msgs.append(("Risk Ajanı", f"Zirvede teminat getirisi %{peak:+.1f} idi, şimdi %{g:+.1f}. Zirve kârın %{min((1 - g / peak) * 100, 100):.0f} kadarı geri gitti; kalanı cebe koyalım."))
    elif g <= CUT_LOSS and trend < 0:
        r_vote = True
        msgs.append(("Risk Ajanı", f"Teminatta %{g:.1f} zarar var ve trend aleyhte. Stop'u beklemeden zararı keselim."))
    else:
        msgs.append(("Risk Ajanı", f"Teminat getirisi %{g:+.1f} (zirve %{peak:+.1f}). Sınırlar içinde."))

    # Kırmızı Takım: şeytanın avukatı
    k_vote = False
    pull = peak - g
    if sgn * sentiment <= -0.4:
        k_vote = True
        msgs.append(("Kırmızı Takım", f"Haberler pozisyonun tersine döndü ({sentiment:+.2f}). Riskli, kapatmayı destekliyorum."))
    elif pull < 2 * noise:
        msgs.append(("Kırmızı Takım", f"Geri çekilme %{pull:.1f}, dakikalık normal oynama ~%{noise:.1f}. Bu gürültü olabilir; erken kapatmayalım."))
    elif t_vote or r_vote:
        k_vote = True
        msgs.append(("Kırmızı Takım", f"Geri çekilme (%{pull:.1f}) normal oynamanın (~%{noise:.1f}) çok üstünde. Gürültü değil, katılıyorum."))
    else:
        msgs.append(("Kırmızı Takım", "Kapatmak için güçlü bir sebep görmüyorum."))

    votes = sum([t_vote, r_vote, k_vote])
    close = votes >= 2
    why = ("kâr koruma" if g > 0 else "zarar kes") if close else ""
    msgs.append(("Yönetici", f"{votes}/3 kapat oyu. " + (f"KAPATIYORUZ ({why})." if close else "Pozisyon açık kalıyor.")))
    p["_peak"] = peak
    notable = close or votes >= 1
    return close, why, (msgs if notable else [])
