import datetime
import io
import json
import os
import re
import sys
import time
from zoneinfo import ZoneInfo

try:
    PRAGUE_TZ = ZoneInfo("Europe/Prague")
except Exception:
    PRAGUE_TZ = None


def ted_cz():
    """Vrátí aktuální datetime v časové zóně Europe/Prague (i na UTC serverech GitHub Actions)."""
    if PRAGUE_TZ is not None:
        return datetime.datetime.now(PRAGUE_TZ)
    return datetime.datetime.now()


def dnes_cz():
    """Vrátí dnešní datum v časové zóně Europe/Prague."""
    return ted_cz().date()

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("Chybí závislosti. Nainstaluj je příkazem:")
    print("  pip install requests beautifulsoup4")
    sys.exit(1)

try:
    import pdfplumber
except ImportError:
    print("Chybí závislost pdfplumber. Nainstaluj ji příkazem:")
    print("  pip install pdfplumber")
    sys.exit(1)

try:
    import pytesseract
    from PIL import Image, ImageFilter
except ImportError:
    print("Chybí závislosti pytesseract/Pillow. Nainstaluj je příkazem:")
    print("  pip install pytesseract pillow")
    sys.exit(1)

# Cesta k programu Tesseract OCR (samotný Python balíček pytesseract je jen obálka).
# Na Windows používáme natvrdo zadanou instalaci; jinde (např. GitHub Actions na Ubuntu,
# kde je tesseract nainstalovaný přes apt) necháme pytesseract najít binárku v PATH.
_TESSERACT_WINDOWS_CESTA = (
    r"C:\Users\trtik ondrej\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"
)
if os.path.exists(_TESSERACT_WINDOWS_CESTA):
    pytesseract.pytesseract.tesseract_cmd = _TESSERACT_WINDOWS_CESTA


def stahni_odpoved(url, nazev, pokusy=3):
    """Vrátí Response (HTTP 200), nebo None, když se stažení nepodaří ani po opakování.

    Krátké výpadky sítě nebo pomalá odpověď serveru (typicky z GitHub Actions)
    se tak nepromítnou do menu jako "nedostupné"."""
    for pokus in range(1, pokusy + 1):
        try:
            response = requests.get(url, timeout=20)
            if response.status_code == 200:
                return response
            print(f"  [{nazev}] HTTP {response.status_code} ({url}), pokus {pokus}/{pokusy}")
            if "text" in response.headers.get("Content-Type", ""):
                print(f"  {response.text[:300]}")
        except requests.exceptions.RequestException as e:
            print(f"  [{nazev}] Chyba sítě: {e} ({url}), pokus {pokus}/{pokusy}")
        if pokus < pokusy:
            time.sleep(2 * pokus)
    return None


def stahni(url, nazev):
    """Vrátí HTML string, nebo None při jakékoliv chybě sítě / HTTP."""
    response = stahni_odpoved(url, nazev)
    return response.text if response is not None else None


def nedostupne(nazev, duvod="Menu není dostupné"):
    return {"restaurace": nazev, "dostupne": False, "duvod": duvod}


def scrape_korzar():
    nazev = "Korzar"
    html = stahni("https://korzar.com/obedove-menu", nazev)
    if html is None:
        return nedostupne(nazev)

    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="lunch-meal-items__table")
    if not table:
        print(f"  [{nazev}] Tabulka menu nenalezena. Prvních 500 znaků:")
        print(f"  {html[:500]}")
        return nedostupne(nazev)

    polozky = []
    for radek in table.find_all("tr"):
        nazev_el = radek.find("span", class_="lunch-meal-item__name")
        if not nazev_el:
            continue
        jidlo = nazev_el.get_text(strip=True)
        cena = "v ceně"
        cena_sloupec = radek.find("div", class_=lambda c: c and "is-one-quarter" in c)
        if cena_sloupec:
            cena_el = cena_sloupec.find("p", class_="has-text-right")
            if cena_el:
                text = cena_el.get_text(strip=True)
                if text:
                    cena = text
        polozky.append({"nazev": jidlo, "cena": cena})

    if not polozky:
        return nedostupne(nazev)

    return {"restaurace": nazev, "dostupne": True, "polozky": polozky}


def scrape_pizzerie_viva():
    nazev = "Pizzerie VIVA"
    html = stahni("https://pizzerie-viva.cz/", nazev)
    if html is None:
        return nedostupne(nazev)

    soup = BeautifulSoup(html, "html.parser")
    bloky = soup.find_all(
        "div",
        class_="bg-menu-gradient rounded-corners shadow-menubox menu-1 menu-same-height",
    )
    if not bloky:
        print(f"  [{nazev}] Blok s denním menu nenalezen. Prvních 500 znaků:")
        print(f"  {html[:500]}")
        return nedostupne(nazev)

    blok = bloky[0]
    h3 = blok.find("h3")
    den = h3.get_text(strip=True) if h3 else ""
    h5 = blok.find("h5")
    datum = h5.get_text(strip=True) if h5 else ""

    polozky = []
    seznam = blok.find("ul", class_="list-group")
    if seznam:
        buffer_jidlo = ""
        for li in seznam.find_all("li", class_="list-group-item"):
            nazev_el = li.find("div", class_="menu-item")
            jidlo = nazev_el.get_text(" ", strip=True) if nazev_el else ""
            if not jidlo:
                continue
            cena_el = li.find("div", class_="menu-item-price")
            cena_text = cena_el.get_text(strip=True) if cena_el else ""

            if not cena_text:
                je_polevka = (
                    not buffer_jidlo
                    and not re.match(r"^\d+[.)]\s*", jidlo)
                    and (not polozky or re.search(r"pol[eé]vk|kr[eé]m|v[yý]var", jidlo, re.I))
                )
                if je_polevka:
                    polozky.append({"nazev": jidlo, "cena": "v ceně"})
                else:
                    sep = " " if buffer_jidlo.endswith((",", "-", "–", "—")) else ", "
                    buffer_jidlo = f"{buffer_jidlo}{sep}{jidlo}" if buffer_jidlo else jidlo
            else:
                if buffer_jidlo:
                    sep = " " if buffer_jidlo.endswith((",", "-", "–", "—")) else ", "
                    plny_nazev = f"{buffer_jidlo}{sep}{jidlo}"
                    buffer_jidlo = ""
                else:
                    plny_nazev = jidlo
                plny_nazev = re.sub(r"^\d+[.)]\s*", "", plny_nazev).strip()
                polozky.append({"nazev": plny_nazev, "cena": cena_text})

        if buffer_jidlo:
            plny_nazev = re.sub(r"^\d+[.)]\s*", "", buffer_jidlo).strip()
            polozky.append({"nazev": plny_nazev, "cena": "v ceně"})

    if not polozky:
        return nedostupne(nazev)

    return {"restaurace": nazev, "dostupne": True, "den": den, "datum": datum, "polozky": polozky}


def scrape_sono():
    nazev = "SONO Grill & Bar"
    html = stahni("https://www.sonogrillbar.cz/obedove-menu/", nazev)
    if html is None:
        return nedostupne(nazev)

    dnesni_den = dnes_cz().weekday()  # 0 = Pondělí, 4 = Pátek
    if dnesni_den > 4:
        return nedostupne(nazev)

    soup = BeautifulSoup(html, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")

    # Hledáme nejhlubší kontejner obsahující menu dnů
    deepest = soup.find(
        lambda e: e.name == "div"
        and "PONDĚLÍ" in e.get_text()
        and "PÁTEK" in e.get_text()
        and not any("PONDĚLÍ" in c.get_text() and "PÁTEK" in c.get_text() for c in e.find_all("div"))
    )
    if deepest:
        full_text = deepest.get_text(separator="\n")
    else:
        full_text = soup.get_text(separator="\n")

    full_text = full_text.replace("\xa0", " ")

    dny_mapa = {0: "pondělí", 1: "úterý", 2: "středa", 3: "čtvrtek", 4: "pátek"}
    hledany_den = dny_mapa[dnesni_den]

    # Rozdělení na jednotlivé dny
    pattern = r"(?i)\b(PONDĚLÍ|ÚTERÝ|STŘEDA|ČTVRTEK|PÁTEK|TÝDENNÍ\s*NABÍDKA)\b"
    splits = list(re.finditer(pattern, full_text))

    dnesni_text = None
    for i, match in enumerate(splits):
        token = match.group(1).lower().strip()
        if "týdenní" in token:
            break
        if token == hledany_den:
            start = match.end()
            end = splits[i + 1].start() if i + 1 < len(splits) else len(full_text)
            dnesni_text = full_text[start:end].strip()
            break

    if not dnesni_text:
        print(f"  [{nazev}] Sekce pro den '{hledany_den}' nebyla nalezena.")
        return nedostupne(nazev)

    if "uzavřen" in dnesni_text.lower():
        return nedostupne(nazev, "Kuchyně je dnes zavřená")

    polozky = []
    # Každé jídlo má název a končí cenou např. "195 Kč" nebo "55Kč"
    item_re = re.compile(r"(.+?)\s*(\d{2,4})\s*Kč", re.DOTALL)
    for m in item_re.finditer(dnesni_text):
        name = re.sub(r"\s+", " ", m.group(1)).strip(" -:,;.\n\t")
        price = f"{m.group(2)} Kč"
        if name:
            polozky.append({"nazev": name.capitalize(), "cena": price})

    if not polozky:
        print(f"  [{nazev}] Žádné položky pro dnešní den nenalezeny.")
        return nedostupne(nazev)

    return {"restaurace": nazev, "dostupne": True, "polozky": polozky}


PRIMU_POLEVKA_REGEX = re.compile(r"Pol[eé]vka\s*[-–—:]?\s*(.+)$", re.IGNORECASE)
PRIMU_POLOZKA_REGEX = re.compile(r"^\s*[1-4][.)]\s*(.+)$")
# OCR obvykle nepozná dvousloupcový layout obrázku a cenu připojí rovnou
# za text jídla na stejný řádek (např. "...tatarka (a.1.3.7.10.) 154 ,-").
PRIMU_CENA_KONEC_REGEX = re.compile(r'(\d{2,4})\s*[\s,.\-;=„"]*$')
# Řádek, který obsahuje jen samotnou cenu a interpunkci OCR šumu (nový layout,
# viz _primu_radky_s_pozici níže) — bez písmen, jen číslo + ",-" apod.
PRIMU_CENA_TOKEN_REGEX = re.compile(r'^(\d{2,4})\s*[\s,.\-„"=]*$')


def _primu_radky_s_pozici(obrazek_ocr):
    """OCR obrázku, ale místo prostého textu vrátí řádky i s jejich pozicí (Y-souřadnicí).

    Menu má dvousloupcový layout — název jídla vlevo, cena vpravo na stejné výšce.
    Tesseract ale při čtení textu ("image_to_string") čte sloupce jako samostatné
    bloky, takže se ceny v textu objeví daleko od svých jídel a i pořadí dnů se
    může popřehazovat podle libovolných detailů layoutu (párování podle pořadí
    v textu se muselo opravovat už 3×, pokaždé se to znovu rozbilo). Skutečná
    pozice na obrázku je na pořadí čtení nezávislá, proto párujeme podle ní.
    """
    data = pytesseract.image_to_data(obrazek_ocr, lang="ces", output_type=pytesseract.Output.DICT)
    seskupene = {}
    for i in range(len(data["text"])):
        text = data["text"][i].strip()
        if not text:
            continue
        klic = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        top, left = data["top"][i], data["left"][i]
        polozka = seskupene.setdefault(klic, {"slova": [], "top": top, "bottom": top + data["height"][i]})
        polozka["slova"].append((left, text))
        polozka["top"] = min(polozka["top"], top)
        polozka["bottom"] = max(polozka["bottom"], top + data["height"][i])

    radky = [
        {"text": " ".join(t for _, t in sorted(p["slova"])), "top": p["top"], "bottom": p["bottom"]}
        for p in seskupene.values()
    ]
    radky.sort(key=lambda r: r["top"])
    return radky


def _primu_ceny_vpravo(obrazek):
    """Druhý OCR průchod jen přes pravý sloupec s cenami.

    Ceny jsou tučně, kurzívou a daleko vpravo — OCR celé stránky je občas vůbec
    nezachytí (a pak by nešlo spárovat ceny s jídly). Samostatný výřez sloupce je
    přečte spolehlivě. Vrací řádky ve stejném tvaru a souřadnicích (2× zvětšený
    obrázek) jako _primu_radky_s_pozici, takže se dají prostě přidat k ostatním.
    """
    sedy = obrazek.convert("L")
    vyrez = sedy.crop((int(sedy.width * 0.88), 0, sedy.width, sedy.height))
    vyrez = vyrez.resize((vyrez.width * 3, vyrez.height * 3), Image.LANCZOS)
    data = pytesseract.image_to_data(
        vyrez, lang="ces", config="--psm 6", output_type=pytesseract.Output.DICT
    )
    ceny = []
    for i in range(len(data["text"])):
        m = re.match(r"^(\d{2,4})\W*$", data["text"][i].strip())
        if m:
            # výřez je 3× zvětšený, ostatní řádky jsou ve 2× zvětšeném obrázku
            top = data["top"][i] * 2 // 3
            ceny.append({"text": m.group(1), "top": top, "bottom": top + data["height"][i] * 2 // 3})
    return ceny


def _primu_spar_cenu(text, top, bottom, ceny_radky):
    """Vrátí (název, cena) pro řádek položky, nebo (None, None) když se cenu nepodařilo spárovat."""
    m = PRIMU_CENA_KONEC_REGEX.search(text)
    if m:
        nazev = text[: m.start()].strip().rstrip(",.-–;„\" ").strip()
        if nazev:
            return nazev, m.group(1)

    # Cena není přímo v textu (nový layout) — najdeme cenový řádek ve stejné
    # výšce na obrázku (v rámci tolerance na drobné OCR nepřesnosti).
    if not ceny_radky:
        return None, None
    stred = (top + bottom) / 2
    nejblizsi = min(ceny_radky, key=lambda c: abs((c["top"] + c["bottom"]) / 2 - stred))
    if abs((nejblizsi["top"] + nejblizsi["bottom"]) / 2 - stred) > 60:
        return None, None
    return text, nejblizsi["cena"]


def scrape_u_primu():
    nazev = "U Primů"
    html = stahni("https://www.uprimu.cz/tydenni-menu/", nazev)
    if html is None:
        return nedostupne(nazev)

    soup = BeautifulSoup(html, "html.parser")

    obrazek_url = None
    for img in soup.find_all("img"):
        src = img.get("src", "")
        if "menu" in src.lower() and re.search(r"\.(?:jpe?g|png|webp)", src.lower()):
            obrazek_url = src
            break

    if not obrazek_url:
        print(f"  [{nazev}] Obrázek menu nenalezen. Prvních 500 znaků:")
        print(f"  {html[:500]}")
        return nedostupne(nazev)

    # Fallback, kdyby OCR selhalo nebo nebylo spolehlivé.
    obrazek_zaznam = {"restaurace": nazev, "dostupne": True, "typ": "obrazek", "obrazek_url": obrazek_url}

    weekday = dnes_cz().weekday()  # 0 = Pondělí ... 6 = Neděle
    if weekday > 4:
        return nedostupne(nazev)

    obrazek_response = stahni_odpoved(obrazek_url, nazev)
    if obrazek_response is None:
        return obrazek_zaznam

    try:
        obrazek = Image.open(io.BytesIO(obrazek_response.content))
        # PNG obrázky s průhledností převedeme na bílé pozadí, jinak alfa zčerná a zničí OCR.
        if obrazek.mode in ("RGBA", "LA") or (obrazek.mode == "P" and "transparency" in obrazek.info):
            rgba = obrazek.convert("RGBA")
            pozadi = Image.new("RGB", rgba.size, (255, 255, 255))
            pozadi.paste(rgba, mask=rgba.split()[-1])
            obrazek = pozadi
        # Černobílý převod + 2× zvětšení + zaostření výrazně zlepšuje přesnost
        # OCR (ověřeno na reálném menu) oproti předání barevné fotky přímo.
        obrazek_ocr = (
            obrazek.convert("L")
            .resize((obrazek.width * 2, obrazek.height * 2), Image.LANCZOS)
            .filter(ImageFilter.SHARPEN)
        )
        radky = _primu_radky_s_pozici(obrazek_ocr)
        radky += _primu_ceny_vpravo(obrazek)
        radky.sort(key=lambda r: r["top"])
    except Exception as e:
        print(f"  [{nazev}] OCR se nepodařilo spustit / přečíst: {e}")
        return obrazek_zaznam

    # Bezpečnostní kontrola: index podle dne v týdnu je spolehlivý jen tehdy,
    # když OCR najde přesně 5 "Polévka" (5 dní). Při selhání zobrazíme obrázek.
    polevky = [r for r in radky if PRIMU_POLEVKA_REGEX.search(r["text"])]

    if len(polevky) != 5:
        print(
            f"  [{nazev}] OCR rozpoznávání není spolehlivé, nenalezeno přesně 5 "
            f"řádků s polévkou (nalezeno {len(polevky)}) — zobrazuji obrázek."
        )
        return obrazek_zaznam

    dnesni_polevka = polevky[weekday]
    dalsi_top = polevky[weekday + 1]["top"] if weekday + 1 < len(polevky) else float("inf")
    polevka_nazev = PRIMU_POLEVKA_REGEX.search(dnesni_polevka["text"]).group(1).strip()

    # Blok dnešního dne = vše mezi dnešní a další "Polévkou" podle skutečné
    # pozice na obrázku (ne podle pořadí v OCR textu).
    blok = [r for r in radky if dnesni_polevka["top"] < r["top"] < dalsi_top]

    polozky_radky = [r for r in blok if PRIMU_POLOZKA_REGEX.match(r["text"])]
    if not polozky_radky:
        print(f"  [{nazev}] OCR pro dnešní den nenašlo číslované položky — zobrazuji obrázek.")
        return obrazek_zaznam

    ceny_radky = []
    for r in blok:
        m = PRIMU_CENA_TOKEN_REGEX.match(r["text"])
        if m:
            ceny_radky.append({"cena": m.group(1), "top": r["top"], "bottom": r["bottom"]})

    polozky = [{"nazev": polevka_nazev, "cena": "v ceně"}]
    for r in polozky_radky:
        text_polozky = PRIMU_POLOZKA_REGEX.match(r["text"]).group(1).strip()
        jidlo, cena = _primu_spar_cenu(text_polozky, r["top"], r["bottom"], ceny_radky)
        if not jidlo or not cena:
            print(f"  [{nazev}] Cenu se nepodařilo spárovat s položkou: {text_polozky!r} — zobrazuji obrázek.")
            return obrazek_zaznam
        polozky.append({"nazev": jidlo, "cena": f"{cena} Kč"})

    return {"restaurace": nazev, "dostupne": True, "polozky": polozky}


DNY_V_TYDNU = {
    0: "Pondělí",
    1: "Úterý",
    2: "Středa",
    3: "Čtvrtek",
    4: "Pátek",
    5: "Sobota",
    6: "Neděle",
}
DEN_REGEX = re.compile(r"^(Pondělí|Úterý|Středa|Čtvrtek|Pátek|Sobota|Neděle):")
POLEVKA_REGEX = re.compile(r"^0,[23]\s*l\b", re.IGNORECASE)
CENA_REGEX = re.compile(r"(\d+,-)\s*$")


def scrape_u_nemilosrdnych_bratri():
    nazev = "U Nemilosrdných Bratří"
    html = stahni("https://unemilosrdnychbratri.cz/?lang=cs", nazev)
    if html is None:
        return nedostupne(nazev)

    soup = BeautifulSoup(html, "html.parser")
    odkaz = None
    for a in soup.find_all("a"):
        if "Obědová nabídka" in a.get_text():
            odkaz = a
            break

    if not odkaz or not odkaz.get("href"):
        print(f"  [{nazev}] Odkaz na obědovou nabídku nenalezen. Prvních 500 znaků:")
        print(f"  {html[:500]}")
        return nedostupne(nazev)

    pdf_url = odkaz["href"]

    pdf_response = stahni_odpoved(pdf_url, nazev)
    if pdf_response is None:
        return nedostupne(nazev)

    try:
        with pdfplumber.open(io.BytesIO(pdf_response.content)) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception as e:
        print(f"  [{nazev}] PDF se nepodařilo přečíst: {e}")
        return nedostupne(nazev)

    if not text.strip():
        print(f"  [{nazev}] PDF neobsahuje žádný text ({pdf_url}).")
        return nedostupne(nazev)

    dnes = DNY_V_TYDNU[dnes_cz().weekday()]

    radky = [r.strip() for r in text.splitlines()]
    dny_v_pdf = [(i, m.group(1)) for i, r in enumerate(radky) if (m := DEN_REGEX.match(r))]

    sekce = None
    for idx, (i, den) in enumerate(dny_v_pdf):
        if den == dnes:
            start = i + 1
            konec = dny_v_pdf[idx + 1][0] if idx + 1 < len(dny_v_pdf) else len(radky)
            sekce = radky[start:konec]
            break

    if sekce is None:
        print(f"  [{nazev}] Sekce pro den '{dnes}' v PDF nenalezena. Prvních 300 znaků:")
        print(f"  {text[:300]}")
        return nedostupne(nazev)

    polozky = []
    polevka_najdena = False
    buffer = ""
    for radek in sekce:
        if not radek:
            continue
        if not polevka_najdena and POLEVKA_REGEX.match(radek) and not CENA_REGEX.search(radek):
            polozky.append({"nazev": radek, "cena": "v ceně"})
            polevka_najdena = True
            continue

        buffer = f"{buffer} {radek}".strip() if buffer else radek
        m = CENA_REGEX.search(buffer)
        if m:
            polozky.append({"nazev": buffer[: m.start()].strip(), "cena": m.group(1)})
            buffer = ""

    if not polozky:
        print(f"  [{nazev}] Sekce pro den '{dnes}' neobsahuje žádné položky s cenou: {sekce!r}")
        return nedostupne(nazev)

    return {"restaurace": nazev, "dostupne": True, "polozky": polozky}


FRESH_POLEVKA_REGEX = re.compile(r"^Pol[eé]vka\s*:\s*(.+)$", re.IGNORECASE)
FRESH_POLOZKA_REGEX = re.compile(r"^\s*[1-9][.)]\s*(.+)$")
FRESH_CENA_REGEX = re.compile(r"(\d+)\s*K[cč]\s*$", re.IGNORECASE)


def _fresh_cena_z_radku(text):
    """Rozdělí text položky na (název, cena) podle ceny 've tvaru "xxx Kč" na konci řádku."""
    m = FRESH_CENA_REGEX.search(text)
    if not m:
        return None, None
    nazev = text[: m.start()].strip()
    if not nazev:
        return None, None
    return nazev, m.group(1)


def scrape_fresh_menu():
    nazev = "Fresh Menu (Šumavská/Veveří)"
    html = stahni("http://www.fresh-menu.cz/", nazev)
    if html is None:
        return nedostupne(nazev)

    soup = BeautifulSoup(html, "html.parser")
    pdf_url = None
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "centrum_sumavska_veveri" in href.lower() and href.lower().endswith(".pdf"):
            pdf_url = href
            break

    if not pdf_url:
        print(f"  [{nazev}] Odkaz na týdenní menu nenalezen. Prvních 500 znaků:")
        print(f"  {html[:500]}")
        return nedostupne(nazev)

    pdf_response = stahni_odpoved(pdf_url, nazev)
    if pdf_response is None:
        return nedostupne(nazev)

    try:
        with pdfplumber.open(io.BytesIO(pdf_response.content)) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception as e:
        print(f"  [{nazev}] PDF se nepodařilo přečíst: {e}")
        return nedostupne(nazev)

    if not text.strip():
        print(f"  [{nazev}] PDF neobsahuje žádný text ({pdf_url}).")
        return nedostupne(nazev)

    dnes = DNY_V_TYDNU[dnes_cz().weekday()]

    radky = [r.strip() for r in text.splitlines()]
    dny_v_pdf = [(i, m.group(1)) for i, r in enumerate(radky) if (m := DEN_REGEX.match(r))]

    sekce = None
    for idx, (i, den) in enumerate(dny_v_pdf):
        if den == dnes:
            start = i + 1
            konec = dny_v_pdf[idx + 1][0] if idx + 1 < len(dny_v_pdf) else len(radky)
            sekce = radky[start:konec]
            break

    if sekce is None:
        print(f"  [{nazev}] Sekce pro den '{dnes}' v PDF nenalezena.")
        return nedostupne(nazev)

    polozky = []
    for radek in sekce:
        polevka_m = FRESH_POLEVKA_REGEX.match(radek)
        if polevka_m:
            polozky.append({"nazev": polevka_m.group(1).strip(), "cena": "v ceně"})
            continue
        polozka_m = FRESH_POLOZKA_REGEX.match(radek)
        if not polozka_m:
            continue
        jidlo, cena = _fresh_cena_z_radku(polozka_m.group(1))
        if jidlo and cena:
            polozky.append({"nazev": jidlo, "cena": f"{cena} Kč"})

    if not polozky:
        print(f"  [{nazev}] Pro den '{dnes}' nebyly nalezeny žádné položky.")
        return nedostupne(nazev)

    if len(polozky) < 6:
        print(
            f"  [{nazev}] Upozornění: pro den '{dnes}' nalezeno jen {len(polozky)} položek (méně než obvyklých 6), zobrazuji co je k dispozici."
        )

    return {"restaurace": nazev, "dostupne": True, "polozky": polozky}


DREVAK_HEADER_REGEX = re.compile(
    r"^(Pondělí|Úterý|Středa|Čtvrtek|Pátek|Sobota|Neděle)\b.*?Polévka:\s*(.+)$"
)
DREVAK_POLOZKA_REGEX = re.compile(r"^\d+\)\s*(.+)$")
DREVAK_CENA_REGEX = re.compile(r"(\d+)\s*$")


def scrape_u_drevaka():
    nazev = "U Dřeváka Beer&Grill"
    html = stahni("https://udrevaka.cz/menu/pages/poledni-menu", nazev)
    if html is None:
        return nedostupne(nazev)

    soup = BeautifulSoup(html, "html.parser")
    dnes = DNY_V_TYDNU[dnes_cz().weekday()]

    polozky = None
    aktualni_den = None
    for p in soup.find_all("p"):
        text = p.get_text(" ", strip=True)

        if p.find("strong"):
            m = DREVAK_HEADER_REGEX.match(text)
            aktualni_den = m.group(1) if m else None
            if aktualni_den == dnes:
                polozky = [{"nazev": m.group(2).strip(), "cena": "v ceně"}]
            continue

        if aktualni_den != dnes or polozky is None:
            continue

        polozka_m = DREVAK_POLOZKA_REGEX.match(text)
        obsah = polozka_m.group(1) if polozka_m else text
        cena_m = DREVAK_CENA_REGEX.search(obsah)
        if not cena_m:
            continue
        polozky.append({"nazev": obsah[: cena_m.start()].strip(), "cena": f"{cena_m.group(1)} Kč"})

    if not polozky:
        print(f"  [{nazev}] Sekce pro den '{dnes}' nenalezena nebo je prázdná.")
        return nedostupne(nazev)

    return {"restaurace": nazev, "dostupne": True, "polozky": polozky}


def scrape_plzensky_dvur():
    nazev = "Plzeňský dvůr"
    # Podrobnější menu včetně polévek je na podstránce /tydenni-menu
    html = stahni("https://plzenskydvur.cz/tydenni-menu", nazev)
    if html is None:
        html = stahni("https://plzenskydvur.cz/", nazev)
        if html is None:
            return nedostupne(nazev)

    dnesni_den = dnes_cz().weekday()  # 0 = Pondělí, 4 = Pátek
    if dnesni_den > 4:
        return nedostupne(nazev)

    soup = BeautifulSoup(html, "html.parser")
    dny_mapa = {0: "pondělí", 1: "úterý", 2: "středa", 3: "čtvrtek", 4: "pátek"}
    hledany_den = dny_mapa[dnesni_den]

    # Zkusíme najít sekci dne v /tydenni-menu
    day_divs = soup.find_all("div", class_=lambda c: c and "day-menu" in c)
    dnesni_div = None
    for dd in day_divs:
        h3 = dd.find("h3")
        if h3 and hledany_den in h3.get_text().lower():
            dnesni_div = dd
            break

    polozky = []
    if dnesni_div:
        has_soup = False
        for fi in dnesni_div.find_all("div", class_=lambda c: c and "food-item" in c):
            cat = fi.find("div", class_="food-category")
            cat_txt = cat.get_text(strip=True) if cat else ""
            title = fi.find("div", class_="food-title")
            title_txt = re.sub(r"\s+", " ", title.get_text(strip=True)) if title else ""
            price = fi.find("div", class_="food-price")
            price_txt = price.get_text(strip=True) if price else ""

            if not title_txt:
                continue

            if "polévk" in cat_txt.lower() or "polévk" in title_txt.lower():
                has_soup = True
                nazev_polevky = title_txt
                if not re.search(r"polévk|krém|vývar", nazev_polevky, re.I):
                    nazev_polevky = f"Polévka: {nazev_polevky}"
                polozky.append({"nazev": nazev_polevky, "cena": price_txt or "v ceně"})
            else:
                polozky.append({"nazev": title_txt, "cena": price_txt or "v ceně"})

        # Pokud personál v CMS nevyplnil polévku (např. v pondělí), doplníme polévku dle denní nabídky v ceně
        if not has_soup:
            polozky.insert(0, {"nazev": "Polévka dle denní nabídky", "cena": "v ceně"})
    else:
        # Fallback na původní parsování z homepage
        jidla = []
        for div in soup.find_all("div", class_=lambda c: c and "food-item" in c):
            cat_el = div.find("div", class_="food-category")
            title_el = div.find("div", class_="food-title")
            if not cat_el or not title_el:
                continue
            oznaceni = cat_el.get_text(strip=True)
            jidlo = re.sub(r"\s+", " ", title_el.get_text(strip=True))
            if oznaceni and jidlo:
                jidla.append((oznaceni, jidlo))

        ceny = {}
        for div in soup.find_all("div", class_="price-item"):
            cat_el = div.find("div", class_="category-title")
            price_el = div.find("div", class_="category-price")
            if cat_el and price_el:
                ceny[cat_el.get_text(strip=True)] = price_el.get_text(strip=True)

        for oznaceni, jidlo in jidla:
            cena = ceny.get(oznaceni, "v ceně")
            polozky.append({"nazev": jidlo, "cena": cena})

        polozky.insert(0, {"nazev": "Polévka dle denní nabídky", "cena": "v ceně"})

    if not polozky:
        return nedostupne(nazev)

    polozky.sort(key=lambda p: p["cena"] != "v ceně")

    return {"restaurace": nazev, "dostupne": True, "polozky": polozky}


# --- Hlavní běh ---

SCRAPERY = [
    ("Korzar", scrape_korzar),
    ("Pizzerie VIVA", scrape_pizzerie_viva),
    ("SONO Grill & Bar", scrape_sono),
    ("Fresh Menu (Šumavská/Veveří)", scrape_fresh_menu),
    ("Plzeňský dvůr", scrape_plzensky_dvur),
    ("U Nemilosrdných Bratří", scrape_u_nemilosrdnych_bratri),
    ("U Primů", scrape_u_primu),
    ("U Dřeváka Beer&Grill", scrape_u_drevaka),
]


def _nacist_existujici_menu(cesta="menu.json"):
    """Načte předchozí menu.json jako mapu {restaurace: zaznam} pro případ ochrany dnešních dat."""
    if not os.path.exists(cesta):
        return {}
    try:
        with open(cesta, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return {r["restaurace"]: r for r in data if isinstance(r, dict) and "restaurace" in r}
    except Exception:
        pass
    return {}


def main():
    ted = ted_cz()
    dnes_iso = ted.date().isoformat()
    cas_aktualizace = ted.strftime("%H:%M")

    existujici = _nacist_existujici_menu("menu.json")
    vysledky = []

    for nazev, scraper in SCRAPERY:
        try:
            vysledek = scraper()
        except Exception as e:
            print(f"  [{nazev}] Neočekávaná chyba scraperu: {e}")
            vysledek = nedostupne(nazev)

        vysledek["datum"] = dnes_iso
        vysledek["aktualizovano"] = cas_aktualizace

        # Pojistka: pokud dnešní menu už bylo úspěšně staženo dříve dnes a nový běh
        # selhal (např. krátký výpadek nebo zpožděný večerní běh), ponecháme platná dnešní data.
        predchozi = existujici.get(vysledek.get("restaurace", nazev))
        if predchozi and predchozi.get("datum") == dnes_iso:
            nove_nedostupne = predchozi.get("dostupne") and not vysledek.get("dostupne")
            nove_jen_obrazek = (
                predchozi.get("dostupne")
                and vysledek.get("typ") == "obrazek"
                and predchozi.get("polozky")
            )
            if nove_nedostupne or nove_jen_obrazek:
                print(
                    f"  [{nazev}] Ponechávám dřívější úspěšně stažené dnešní menu "
                    f"(z {predchozi.get('aktualizovano', '?')})."
                )
                vysledek = predchozi
            else:
                # Pokud se dnešní obsah restaurace vůbec nezměnil, ponecháme původní čas
                # aktualizace, aby záložní běhy negenerovaly prázdné commity v gitu.
                stejny_obsah = all(
                    vysledek.get(k) == predchozi.get(k)
                    for k in ("dostupne", "duvod", "typ", "obrazek_url", "polozky")
                )
                if stejny_obsah and predchozi.get("aktualizovano"):
                    vysledek["aktualizovano"] = predchozi["aktualizovano"]

        vysledky.append(vysledek)

    with open("menu.json", "w", encoding="utf-8") as f:
        json.dump(vysledky, f, ensure_ascii=False, indent=2)

    print(f"\n--- Souhrn ({dnes_iso} {cas_aktualizace} CET/CEST) ---")
    for v in vysledky:
        if v["dostupne"]:
            if v.get("typ") == "obrazek":
                print(f"{v['restaurace']}: obrázek menu nalezen — {v['obrazek_url']}")
            else:
                pocet = len(v.get("polozky", []))
                print(f"{v['restaurace']}: nalezeno {pocet} položek")
        else:
            print(f"{v['restaurace']}: {v['duvod']}")


if __name__ == "__main__":
    main()
