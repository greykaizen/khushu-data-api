#!/usr/bin/env python3
"""Build events.db: core Islamic events, Seerah/classical scholars, MPREA country sightings & localizations."""
import datetime
import json
import os
import re
import sqlite3

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MPR = os.path.abspath(os.path.join(ROOT, "..", "mprea"))
BLD = os.path.join(ROOT, "data", "build")
os.makedirs(BLD, exist_ok=True)

# Confirmed upstream typos in mprea/data/calendar_recovered/hijri_live.json
# Keyed by (country_code, str_year, month_index_0_based) -> corrected dd-mm-yyyy
TYPO_FIXES = {
    ("bn", "1441", 6): "25-2-2020",   # was 27-2-2020 (32d/28d) -> matches default/bd 25-2-2020
    ("bn", "1442", 11): "11-7-2021",  # year typo 11-7-2020 -> 11-7-2021
    ("jo", "1443", 7): "5-3-2022",    # month typo 5-5-2022 -> 5-3-2022
    ("bn", "1444", 7): "22-2-2023",   # 24-2-2023 made m7=31d, m8=27d -> 22-2-2023 (29d/29d)
    ("bn", "1444", 10): "21-5-2023",  # digit typo 25-5-2023 -> 21-5-2023 (33d/26d -> 29d/30d)
    ("ir", "1445", 6): "13-1-2024",   # 14-1-2024 made m6=32d -> 13-1-2024 (31d/30d, aligns default)
    ("bd", "1445", 11): "8-6-2024",   # 7-6-2024 made m11=27d; BD observed Dhul Hijjah 8-6-2024
    ("in", "1445", 11): "8-6-2024",   # 7-6-2024 made m11=27d, m12=31d; IN observed 8-6-2024
    ("nz", "1445", 11): "8-6-2024",   # 7-6-2024 made m11=27d, m12=31d; NZ observed 8-6-2024
    ("jo", "1445", 11): "7-6-2024",   # month typo 7-4-2024 -> 7-6-2024
    ("dz", "1446", 6): "1-1-2025",    # year typo 1-1-2024 -> 1-1-2025
    ("af", "1447", 0): "26-6-2025",   # digit typo 17-6-2025 -> 26-6-2025 (38d -> 29d)
    ("ca", "1448", 9): "9-3-2027",    # year typo 9-3-2028 -> 9-3-2027
}

MP_KEY_TO_EVENT_ID = {
    "NewYear": "new_year",
    "LaylatAlMiraj": "isra_miraj",
    "LaylatAlBaraat": "mid_shaban",
    "RamadanStart": "ramadan_begins",
    "EidAlFitr": "eid_al_fitr",
    "DayOfArafah": "arafah",
    "EidAlAdha": "eid_al_adha",
}

EXTRA_WIKI_EN = {
    "Tasua": "https://en.wikipedia.org/wiki/Tasu%27a",
    "Ashura": "https://en.wikipedia.org/wiki/Day_of_Ashura",
    "Mawlid": "https://en.wikipedia.org/wiki/Mawlid",
    "LaylatAlQadr": "https://en.wikipedia.org/wiki/Night_of_Power",
    "HajjBegins": "https://en.wikipedia.org/wiki/Hajj",
    "Tashreeq": "https://en.wikipedia.org/wiki/Ayyam_al-Tashreeq",
    "Badr": "https://en.wikipedia.org/wiki/Battle_of_Badr",
    "Uhud": "https://en.wikipedia.org/wiki/Battle_of_Uhud",
    "Hudaybiyyah": "https://en.wikipedia.org/wiki/Treaty_of_Hudaybiyyah",
    "ConquestOfMecca": "https://en.wikipedia.org/wiki/Conquest_of_Mecca",
    "FarewellSermon": "https://en.wikipedia.org/wiki/Farewell_Pilgrimage",
    "Khadija": "https://en.wikipedia.org/wiki/Khadija_bint_Khuwaylid",
    "AbuBakr": "https://en.wikipedia.org/wiki/Abu_Bakr",
    "Umar": "https://en.wikipedia.org/wiki/Umar",
    "Uthman": "https://en.wikipedia.org/wiki/Uthman",
    "Ali": "https://en.wikipedia.org/wiki/Ali",
    "Fatimah": "https://en.wikipedia.org/wiki/Fatimah",
    "Hasan": "https://en.wikipedia.org/wiki/Hasan_ibn_Ali",
    "Husayn": "https://en.wikipedia.org/wiki/Husayn_ibn_Ali",
    "Aisha": "https://en.wikipedia.org/wiki/Aisha",
    "Khalid": "https://en.wikipedia.org/wiki/Khalid_ibn_al-Walid",
    "AbuHanifa": "https://en.wikipedia.org/wiki/Abu_Hanifa",
    "Malik": "https://en.wikipedia.org/wiki/Malik_ibn_Anas",
    "Shafii": "https://en.wikipedia.org/wiki/Al-Shafi%27i",
    "Ahmad": "https://en.wikipedia.org/wiki/Ahmad_ibn_Hanbal",
    "Bukhari": "https://en.wikipedia.org/wiki/Muhammad_al-Bukhari",
    "Muslim": "https://en.wikipedia.org/wiki/Muslim_ibn_al-Hajjaj",
    "AbuDawud": "https://en.wikipedia.org/wiki/Abu_Dawud_al-Sijistani",
    "Tirmidhi": "https://en.wikipedia.org/wiki/Al-Tirmidhi",
    "Nasai": "https://en.wikipedia.org/wiki/Al-Nasa%27i",
    "IbnMajah": "https://en.wikipedia.org/wiki/Ibn_Majah",
}

CURATED_PACKS = [
    (
        "seerah-historical",
        "Prophetic Seerah & Sacred Months",
        "Ibn Hisham, Ibn Sa'd, al-Tabari, Sahih Muslim",
        1,
    ),
    (
        "scholars-imams",
        "Companions, Ahl al-Bayt & Classical Imams",
        "Al-Dhahabi (Siyar A'lam al-Nubala), al-Tabari, Ibn Kathir",
        0,
    ),
]

CURATED_EVENTS = [
    # ---- Seerah & Sacred Months (default_enabled = 1) ----
    (
        "sacred_rajab",
        "Sacred Month of Rajab Begins",
        7,
        1,
        "MONTH_START",
        "ANNUAL",
        "khushu curated seerah",
        "ESTABLISHED",
        "seerah-historical",
        "Beginning of Rajab, the solitary sacred month among the four sacred months in Islam (Rajab, Dhul-Qa'dah, Dhul-Hijjah, Muharram).",
        "Allamah Ibn Kathir explains that injustice during the sacred months is graver and righteous deeds carry magnified reward (Qur'an 9:36).",
        "Qur'an 9:36; Sahih al-Bukhari 4662",
        None,
        1,
    ),
    (
        "sacred_dhul_qadah",
        "Sacred Month of Dhul-Qa'dah Begins",
        11,
        1,
        "MONTH_START",
        "ANNUAL",
        "khushu curated seerah",
        "ESTABLISHED",
        "seerah-historical",
        "Beginning of Dhul-Qa'dah, opening the three consecutive sacred months leading into Hajj.",
        "Marks the season of preparation for pilgrimage and sanctity of peace throughout early Arabia and Islamic history.",
        "Qur'an 9:36; Sahih al-Bukhari 4662",
        None,
        1,
    ),
    (
        "seerah_hijrah_departure",
        "Hijrah: Departure from Cave Thawr",
        3,
        1,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "HISTORICAL_REPORTED",
        "seerah-historical",
        "Night departure of Prophet Muhammad (peace be upon him) and Abu Bakr al-Siddiq from the Cave of Thawr toward Madinah in 1 AH (September 622 CE).",
        "Demonstrated tawakkul alongside careful planning in preserving the nascent Muslim community.",
        "Qur'an 9:40; Ibn Hisham 2/102; Ibn Sa'd",
        None,
        1,
    ),
    (
        "seerah_quba_arrival",
        "Arrival at Quba (First Masjid)",
        3,
        12,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "HISTORICAL_REPORTED",
        "seerah-historical",
        "Arrival of the Prophet (peace be upon him) at Quba on the outskirts of Madinah in 1 AH, where he laid the foundations of Masjid Quba (some chroniclers report 8 Rabi' al-Awwal).",
        "Masjid Quba is honored in the Qur'an as 'a mosque founded upon piety from the very first day' (Qur'an 9:108).",
        "Qur'an 9:108; al-Tabari; Ibn Kathir (al-Bidayah)",
        None,
        1,
    ),
    (
        "seerah_madinah_entry",
        "Entry into Madinah al-Munawwarah",
        3,
        26,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "HISTORICAL_REPORTED",
        "seerah-historical",
        "Completion of the Prophetic migration with entry into central Yathrib (Madinah) in 1 AH (late Rabi' al-Awwal reports place entry around the 12th–26th).",
        "Initiated the Charter of Madinah, brotherhood between Muhajirun and Ansar, and construction of al-Masjid al-Nabawi.",
        "Ibn Sa'd (Tabaqat); al-Tabari",
        None,
        1,
    ),
    (
        "seerah_qiblah_change",
        "Change of Qiblah to Makkah",
        8,
        15,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "HISTORICAL_REPORTED",
        "seerah-historical",
        "Revelation instructing the Muslim community to turn from Bayt al-Maqdis toward al-Masjid al-Haram in Makkah during Dhuhr prayer (2 AH, Masjid al-Qiblatayn).",
        "Cemented the spiritual identity of the Ummah facing the House built by Ibrahim and Isma'il.",
        "Qur'an 2:144; al-Waqidi; Ibn Sa'd",
        None,
        1,
    ),
    (
        "seerah_badr",
        "Battle of Badr",
        9,
        17,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "ESTABLISHED",
        "seerah-historical",
        "Yawm al-Furqan (Day of Criterion) on Friday 17 Ramadan 2 AH (624 CE), when 313 companions under the Prophet (peace be upon him) prevailed at Badr.",
        "Taught reliance upon Allah through earnest du'a and steadfastness in the face of overwhelming odds.",
        "Qur'an 3:123, 8:41; Sahih al-Bukhari 3951; al-Tabari",
        "Badr",
        1,
    ),
    (
        "seerah_uhud",
        "Battle of Uhud",
        10,
        7,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "HISTORICAL_REPORTED",
        "seerah-historical",
        "Expedition at Mount Uhud in 3 AH (classical sources record 7 Shawwal or Saturday mid-Shawwal), in which Hamza ibn Abd al-Muttalib and seventy companions were martyred.",
        "The Qur'an drew enduring lessons on discipline, obedience to the Messenger, patience in trial, and accountability.",
        "Qur'an 3:121-175; Ibn Hisham; al-Tabari",
        "Uhud",
        1,
    ),
    (
        "seerah_hudaybiyyah",
        "Treaty of Hudaybiyyah Departure",
        11,
        1,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "HISTORICAL_REPORTED",
        "seerah-historical",
        "Departure for Umrah in Dhul-Qa'dah 6 AH leading to the Pledge of Ridwan and the Treaty of Hudaybiyyah.",
        "Described by Allah in Surah al-Fath as 'a manifest victory' (fathan mubina) that opened Arabia to peaceful da'wah.",
        "Qur'an 48:1-18; Sahih al-Bukhari 2731; Ibn Sa'd",
        "Hudaybiyyah",
        1,
    ),
    (
        "seerah_fath_makkah",
        "Conquest of Makkah",
        9,
        20,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "ESTABLISHED",
        "seerah-historical",
        "Peaceful entry into Makkah on 20 Ramadan 8 AH (reports span 10–20 Ramadan), clearing the Ka'bah of idols and proclaiming universal amnesty.",
        "Exemplified magnanimity in victory: 'Go, for you are free,' fulfilling the promise of Surah al-Nasr.",
        "Qur'an 110:1-3; Sahih al-Bukhari 4276; Ibn Hisham",
        "ConquestOfMecca",
        1,
    ),
    (
        "seerah_farewell_sermon",
        "Farewell Sermon at Arafah",
        12,
        9,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated seerah",
        "ESTABLISHED",
        "seerah-historical",
        "Khutbah al-Wada' delivered by Prophet Muhammad (peace be upon him) on 9 Dhul-Hijjah 10 AH during his final Hajj, where Qur'an 5:3 was revealed.",
        "Enshrined human equality regardless of race or lineage, sanctity of life and property, women's rights, and adherence to the Qur'an and Sunnah.",
        "Qur'an 5:3; Sahih Muslim 1218; Sunan Abi Dawud 1905",
        "FarewellSermon",
        1,
    ),

    # ---- Companions, Ahl al-Bayt, Four Imams & Sihah al-Sittah (default_enabled = 0) ----
    (
        "hist_khadijah_passing",
        "Passing of Khadijah bint Khuwaylid",
        9,
        10,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Passing of Umm al-Mu'minin Khadijah bint Khuwaylid (may Allah be pleased with her) in Ramadan, 3 BH (the Year of Sorrow).",
        "The first person to believe in Islam and steadfast supporter of the Prophet, honored by Jibril with greetings of peace from her Lord.",
        "Sahih al-Bukhari 3816-3820; Ibn Sa'd (Tabaqat)",
        "Khadija",
        0,
    ),
    (
        "hist_abu_bakr_passing",
        "Passing of Abu Bakr al-Siddiq",
        6,
        22,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Passing of the first Caliph and closest companion Abu Bakr al-Siddiq (may Allah be pleased with him) on 22 Jumada al-Akhirah 13 AH (634 CE).",
        "Remembered for his unwavering faith during Isra wal-Mi'raj and Hijrah, safeguarding the community, and initiating the compilation of the Qur'an.",
        "al-Tabari (Tarikh); Ibn Kathir (al-Bidayah 7/18)",
        "AbuBakr",
        0,
    ),
    (
        "hist_umar_martyrdom",
        "Martyrdom of Umar ibn al-Khattab",
        12,
        26,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Fatal attack on the second Caliph Umar ibn al-Khattab (may Allah be pleased with him) during Fajr on 26 Dhul-Hijjah 23 AH (passed three days later, buried 1 Muharram 24 AH).",
        "Remembered as al-Faruq for establishing public administration, the Hijri calendar, and exemplary justice.",
        "Sahih al-Bukhari 3700; al-Tabari; Ibn Sa'd",
        "Umar",
        0,
    ),
    (
        "hist_uthman_martyrdom",
        "Martyrdom of Uthman ibn Affan",
        12,
        18,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Martyrdom of the third Caliph Dhu al-Nurayn Uthman ibn Affan (may Allah be pleased with him) on 18 Dhul-Hijjah 35 AH (656 CE).",
        "Preserved the unified Uthmani Mushaf across the Muslim lands and exemplified generosity and modesty.",
        "al-Tabari (Tarikh); al-Dhahabi (Siyar)",
        "Uthman",
        0,
    ),
    (
        "hist_ali_birth",
        "Birth of Ali ibn Abi Talib",
        7,
        13,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Traditional birth anniversary of Ali ibn Abi Talib (may Allah be pleased with him), cousin and son-in-law of the Prophet and fourth Rightly Guided Caliph.",
        "Celebrated for deep juristic wisdom, courage, eloquence, and devotion to the Qur'an and Sunnah.",
        "al-Hakim (Mustadrak); al-Tabari",
        "Ali",
        0,
    ),
    (
        "hist_ali_passing",
        "Martyrdom of Ali ibn Abi Talib",
        9,
        21,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Amir al-Mu'minin Ali ibn Abi Talib (may Allah be pleased with him) on 21 Ramadan 40 AH (661 CE) following an attack at Fajr on 19 Ramadan in Kufah.",
        "The Prophet (peace be upon him) said: 'You are to me as Harun was to Musa, except there is no prophet after me.'",
        "Sahih al-Bukhari 3706; al-Tabari; al-Dhahabi",
        "Ali",
        0,
    ),
    (
        "hist_fatimah_passing",
        "Passing of Fatimah al-Zahra",
        6,
        3,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Passing of Fatimah bint Muhammad (may Allah be pleased with her) in 11 AH, six months after the passing of her father the Prophet (traditionally commemorated 3 Jumada al-Akhirah).",
        "The Prophet (peace be upon him) described her as the leader of the believing women of Paradise.",
        "Sahih al-Bukhari 3623; Ibn Sa'd",
        "Fatimah",
        0,
    ),
    (
        "hist_hasan_birth",
        "Birth of al-Hasan ibn Ali",
        9,
        15,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Birth of al-Hasan ibn Ali (may Allah be pleased with them both) on 15 Ramadan 3 AH in Madinah.",
        "Honored for reconciling between Muslims and fulfilling the Prophetic foretelling: 'Through this son of mine Allah will bring peace between two great Muslim factions.'",
        "Sahih al-Bukhari 2704; al-Dhahabi",
        "Hasan",
        0,
    ),
    (
        "hist_husayn_birth",
        "Birth of al-Husayn ibn Ali",
        8,
        3,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Birth of al-Husayn ibn Ali (may Allah be pleased with them both) on 3 Sha'ban 4 AH in Madinah.",
        "Grandson of the Prophet (peace be upon him), remembered alongside al-Hasan as 'lords of the youth of Paradise.'",
        "Jami' at-Tirmidhi 3768; al-Dhahabi",
        "Husayn",
        0,
    ),
    (
        "hist_husayn_martyrdom",
        "Martyrdom of al-Husayn ibn Ali (Karbala)",
        1,
        10,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Martyrdom of al-Husayn ibn Ali (may Allah be pleased with him) and members of his household at Karbala on 10 Muharram 61 AH (680 CE).",
        "Remembered across the Muslim world for moral courage, refusal to compromise justice, and love for Ahl al-Bayt.",
        "al-Tabari (Tarikh); Ibn Kathir (al-Bidayah 8/190)",
        "Husayn",
        0,
    ),
    (
        "hist_aisha_passing",
        "Passing of Aishah bint Abi Bakr",
        9,
        17,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Umm al-Mu'minin Aishah bint Abi Bakr (may Allah be pleased with her) on 17 Ramadan 58 AH (678 CE) in Madinah.",
        "One of the greatest jurists and narrators of over 2,200 hadiths preserving the inner Prophetic household traditions.",
        "al-Dhahabi (Siyar 2/192); Ibn Sa'd",
        "Aisha",
        0,
    ),
    (
        "hist_khalid_passing",
        "Passing of Khalid ibn al-Walid",
        9,
        18,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Passing of Khalid ibn al-Walid (may Allah be pleased with him), Sayf Allah al-Maslul ('Sword of Allah'), on 18 Ramadan 21 AH in Homs.",
        "Accepted Islam before Fath Makkah and led historic campaigns with unmatched strategic discipline while longing for martyrdom.",
        "Ibn Hajar (al-Isabah); al-Dhahabi",
        "Khalid",
        0,
    ),
    (
        "imam_abu_hanifa_passing",
        "Passing of Imam Abu Hanifa",
        7,
        15,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Passing of Imam Nu'man ibn Thabit Abu Hanifa (may Allah have mercy on him) in Rajab 150 AH (767 CE) in Baghdad (reported around mid-Rajab).",
        "Founder of the Hanafi school of jurisprudence (al-Imam al-A'zam) and pioneer of systematic legal reasoning (qiyas).",
        "al-Khatib al-Baghdadi; al-Dhahabi (Siyar 6/403)",
        "AbuHanifa",
        0,
    ),
    (
        "imam_malik_passing",
        "Passing of Imam Malik ibn Anas",
        3,
        14,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Passing of Imam Malik ibn Anas (may Allah have mercy on him), Imam Dar al-Hijrah, in Rabi' al-Awwal 179 AH (795 CE) in Madinah (reports state 11 or 14 Rabi' al-Awwal).",
        "Author of al-Muwatta and founder of the Maliki school grounded in the living practice of Madinah.",
        "al-Dhahabi (Siyar 8/130); Ibn Kathir",
        "Malik",
        0,
    ),
    (
        "imam_shafii_passing",
        "Passing of Imam al-Shafi'i",
        7,
        29,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Imam Muhammad ibn Idris al-Shafi'i (may Allah have mercy on him) on the last day of Rajab 204 AH (820 CE) in Fustat, Egypt.",
        "Author of al-Risalah and al-Umm, founder of the Shafi'i school and systematizer of Usul al-Fiqh.",
        "al-Bayhaqi (Manaqib); al-Dhahabi (Siyar 10/76)",
        "Shafii",
        0,
    ),
    (
        "imam_ahmad_passing",
        "Passing of Imam Ahmad ibn Hanbal",
        3,
        12,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Imam Ahmad ibn Muhammad ibn Hanbal (may Allah have mercy on him) on Friday 12 Rabi' al-Awwal 241 AH (855 CE) in Baghdad.",
        "Compiler of the grand Musnad (over 27,000 hadiths), founder of the Hanbali school, and model of steadfastness for the Sunnah.",
        "Ibn al-Jawzi (Manaqib Ahmad); al-Dhahabi (Siyar 11/332)",
        "Ahmad",
        0,
    ),
    (
        "imam_bukhari_birth",
        "Birth of Imam al-Bukhari",
        10,
        13,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Birth of Imam Muhammad ibn Isma'il al-Bukhari (may Allah have mercy on him) after Jumu'ah on 13 Shawwal 194 AH (810 CE) in Bukhara.",
        "Compiler of al-Jami' al-Sahih (Sahih al-Bukhari), universally recognized by Sunni scholars as the most authentic book after the Qur'an.",
        "al-Dhahabi (Siyar 12/392); Ibn Hajar (Hady al-Sari)",
        "Bukhari",
        0,
    ),
    (
        "imam_bukhari_passing",
        "Passing of Imam al-Bukhari",
        10,
        1,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Imam al-Bukhari (may Allah have mercy on him) on the night preceding Eid al-Fitr (1 Shawwal 256 AH / 870 CE) in Khartank near Samarkand.",
        "Preserved prophetic traditions with unmatched rigor in chain criticism and juristic chapter organization.",
        "al-Dhahabi (Siyar 12/467)",
        "Bukhari",
        0,
    ),
    (
        "imam_muslim_passing",
        "Passing of Imam Muslim ibn al-Hajjaj",
        7,
        25,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Imam Muslim ibn al-Hajjaj al-Naysaburi (may Allah have mercy on him) on 25 Rajab 261 AH (875 CE) in Nishapur.",
        "Compiler of Sahih Muslim, celebrated for exacting isnad precision and cohesive thematic presentation.",
        "al-Dhahabi (Siyar 12/579); al-Hakim",
        "Muslim",
        0,
    ),
    (
        "imam_abu_dawud_passing",
        "Passing of Imam Abu Dawud al-Sijistani",
        10,
        15,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "HISTORICAL_REPORTED",
        "scholars-imams",
        "Passing of Imam Sulayman ibn al-Ash'ath Abu Dawud (may Allah have mercy on him) on 15 Shawwal 275 AH (889 CE) in Basra.",
        "Compiler of Sunan Abi Dawud, foundational for legal hadith (ahadith al-ahkam) in Islamic jurisprudence.",
        "al-Dhahabi (Siyar 13/216)",
        "AbuDawud",
        0,
    ),
    (
        "imam_tirmidhi_passing",
        "Passing of Imam al-Tirmidhi",
        7,
        13,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Imam Abu Isa Muhammad ibn Isa al-Tirmidhi (may Allah have mercy on him) on Monday night 13 Rajab 279 AH (892 CE) in Termez.",
        "Compiler of Jami' al-Tirmidhi and al-Shama'il al-Muhammadiyyah, pioneer of systematic hadith grading terminology.",
        "al-Sam'ani; al-Dhahabi (Siyar 13/276)",
        "Tirmidhi",
        0,
    ),
    (
        "imam_nasai_passing",
        "Passing of Imam al-Nasa'i",
        2,
        13,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Imam Ahmad ibn Shu'ayb al-Nasa'i (may Allah have mercy on him) on 13 Safar 303 AH (915 CE).",
        "Compiler of al-Sunan al-Sughra (Sunan al-Nasa'i), renowned for strict narrator vetting conditions.",
        "Ibn Yunus; al-Dhahabi (Siyar 14/131)",
        "Nasai",
        0,
    ),
    (
        "imam_ibn_majah_passing",
        "Passing of Imam Ibn Majah",
        9,
        22,
        "HISTORICAL",
        "ANNUAL",
        "khushu curated scholars",
        "ESTABLISHED",
        "scholars-imams",
        "Passing of Imam Muhammad ibn Yazid Ibn Majah al-Qazwini (may Allah have mercy on him) on Monday 22 Ramadan 273 AH (887 CE; eight nights remaining in Ramadan).",
        "Compiler of Sunan Ibn Majah, sixth canonical collection of Sihah al-Sittah.",
        "al-Dhahabi (Siyar 13/280)",
        "IbnMajah",
        0,
    ),
]


def _parse_dd_mm_yyyy(s: str) -> datetime.date:
    d, m, y = map(int, s.strip().split("-"))
    return datetime.date(y, m, d)


def _norm_locale_key(loc: str) -> str:
    if loc == "in":
        return "id"
    if loc == "zh-rCN":
        return "zh-CN"
    return loc


def _strip_tentative(title: str) -> tuple[str, str]:
    cleaned = re.sub(r"\s*\(?\s*~\s*\)?\s*$", "", title).strip()
    if title != cleaned and "~" in title:
        return cleaned, title.strip()
    if title.endswith("(~)"):
        return cleaned, title.strip()
    return title.strip(), f"{cleaned} (~)"


def build_events():
    dst = os.path.join(BLD, "events.db")
    if os.path.exists(dst):
        os.remove(dst)
    c = sqlite3.connect(dst)
    c.executescript(
        """
        CREATE TABLE event_packs(
          id TEXT PRIMARY KEY,
          title TEXT NOT NULL,
          source TEXT NOT NULL,
          default_enabled INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE events(
          id TEXT PRIMARY KEY,
          title TEXT NOT NULL,
          hijri_month INTEGER NOT NULL,
          hijri_day INTEGER NOT NULL,
          category TEXT NOT NULL,
          recurrence TEXT NOT NULL,
          source TEXT NOT NULL,
          confidence TEXT NOT NULL,
          pack_id TEXT NOT NULL DEFAULT 'khushu-core-islamic-events',
          description TEXT NOT NULL DEFAULT '',
          significance TEXT NOT NULL DEFAULT '',
          citation TEXT NOT NULL DEFAULT '',
          wiki_key TEXT,
          default_enabled INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE event_localizations(
          event_id TEXT NOT NULL,
          mp_key TEXT,
          locale TEXT NOT NULL,
          title_confirmed TEXT NOT NULL,
          title_tentative TEXT NOT NULL,
          wiki_url TEXT,
          PRIMARY KEY(event_id, locale)
        );
        CREATE TABLE month_names(
          locale TEXT NOT NULL,
          month_number INTEGER NOT NULL,
          name TEXT NOT NULL,
          PRIMARY KEY(locale, month_number)
        );
        CREATE TABLE weekday_names(
          locale TEXT NOT NULL,
          day_number INTEGER NOT NULL,
          name TEXT NOT NULL,
          PRIMARY KEY(locale, day_number)
        );
        CREATE TABLE country_hijri_tables(
          country_code TEXT NOT NULL,
          hijri_year INTEGER NOT NULL,
          month_starts_json TEXT NOT NULL,
          PRIMARY KEY(country_code, hijri_year)
        );
        CREATE TABLE sightings(
          event_key TEXT NOT NULL,
          hijri_year INTEGER NOT NULL,
          country_code TEXT NOT NULL,
          confirmed INTEGER NOT NULL,
          PRIMARY KEY(event_key, hijri_year, country_code)
        );
        """
    )

    # 1. Core events from khushu-data-api/archive/assets/islamic_calendar/islamic_events.json
    core_path = os.path.join(ROOT, "archive", "assets", "islamic_calendar", "islamic_events.json")
    with open(core_path, encoding="utf-8") as fh:
        core_doc = json.load(fh)
    pk = core_doc.get("packMeta") or {}
    c.execute(
        "INSERT INTO event_packs VALUES(?,?,?,?)",
        (
            pk.get("id", "khushu-core-islamic-events"),
            pk.get("title", "Core Islamic Calendar Events"),
            pk.get("source", "khushu-engine core"),
            1,
        ),
    )
    for row in CURATED_PACKS:
        c.execute("INSERT INTO event_packs VALUES(?,?,?,?)", row)

    for e in core_doc["events"]:
        c.execute(
            "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                e["id"],
                e["title"],
                int(e["hijriMonth"]),
                int(e["hijriDay"]),
                e["category"],
                e["recurrence"],
                e["source"],
                e["confidence"],
                "khushu-core-islamic-events",
                e.get("description", ""),
                e.get("significance", ""),
                e.get("citation", ""),
                e.get("wikiKey"),
                1,
            ),
        )

    for ev in CURATED_EVENTS:
        c.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ev)

    # 2. MPREA holidays_catalog.json localizations, wiki links, month names, weekday names
    hc_path = os.path.join(MPR, "data", "calendar_recovered", "holidays_catalog.json")
    with open(hc_path, encoding="utf-8") as fh:
        hc = json.load(fh)

    holidays = hc["holidays"]
    names_by_var = hc["holiday_names_by_variant"]
    wiki_by_loc = hc["wiki_urls_by_locale"]

    # Normalize & repair MPREA wiki URL quirks cleanly
    def fixed_wiki(loc: str, idx: int, url: str) -> str:
        url = url.replace("https://en.m.wikipedia.org/", "https://en.wikipedia.org/")
        if loc == "tr":
            if idx == 1:  # LaylatAlMiraj was mistakenly set to Berat_Kandili
                return "https://tr.wikipedia.org/wiki/Mira%C3%A7_Kandili"
            if idx == 2:  # LaylatAlBaraat
                return "https://tr.wikipedia.org/wiki/Berat_Kandili"
        return url

    all_loc_keys = set(names_by_var.keys()) | set(wiki_by_loc.keys())
    for loc in sorted(all_loc_keys):
        titles = names_by_var.get(loc)
        urls = wiki_by_loc.get(loc) or wiki_by_loc.get("default")
        store_loc = _norm_locale_key(loc)
        for h in holidays:
            idx = int(h["wiki_index"])
            mp_key = h["key"]
            ev_id = MP_KEY_TO_EVENT_ID[mp_key]
            raw_title = (titles[idx] if titles else None) or names_by_var["generic"][idx]
            confirmed, tentative = _strip_tentative(raw_title)
            url = fixed_wiki(loc, idx, urls[idx])
            c.execute(
                "INSERT OR REPLACE INTO event_localizations VALUES(?,?,?,?,?,?)",
                (ev_id, mp_key, store_loc, confirmed, tentative, url),
            )
            # Keep variant alias 'bd' separate from ISO 'bn' so hosts can match either
            if loc != store_loc:
                c.execute(
                    "INSERT OR REPLACE INTO event_localizations VALUES(?,?,?,?,?,?)",
                    (ev_id, mp_key, loc, confirmed, tentative, url),
                )

    # English Wikipedia links + titles for all non-MP core & curated events
    for row in c.execute("SELECT id, title, wiki_key FROM events").fetchall():
        ev_id, title, wk = row
        existing = c.execute(
            "SELECT 1 FROM event_localizations WHERE event_id=? AND locale='default'",
            (ev_id,),
        ).fetchone()
        if not existing:
            url = EXTRA_WIKI_EN.get(wk) if wk else None
            c.execute(
                "INSERT INTO event_localizations VALUES(?,?,?,?,?,?)",
                (ev_id, wk, "default", title, f"{title} (~)", url),
            )

    for loc, months in hc["islamic_months_by_locale"].items():
        assert len(months) == 12, f"locale {loc} months {len(months)}"
        for m_idx, m_name in enumerate(months, start=1):
            c.execute(
                "INSERT OR REPLACE INTO month_names VALUES(?,?,?)",
                (_norm_locale_key(loc), m_idx, m_name),
            )
            if _norm_locale_key(loc) != loc:
                c.execute(
                    "INSERT OR REPLACE INTO month_names VALUES(?,?,?)",
                    (loc, m_idx, m_name),
                )

    for idx, day_name in enumerate(hc["islamic_days_ar"], start=1):
        c.execute("INSERT INTO weekday_names VALUES(?,?,?)", ("ar", idx, day_name))
    for loc, day_names in hc["islamic_days_by_locale"].items():
        for idx, day_name in enumerate(day_names, start=1):
            c.execute("INSERT INTO weekday_names VALUES(?,?,?)", (loc, idx, day_name))

    # 3. MPREA hijri_live.json country sighting tables + sightings flags (sanitized & validated)
    hl_path = os.path.join(MPR, "data", "calendar_recovered", "hijri_live.json")
    with open(hl_path, encoding="utf-8") as fh:
        hl = json.load(fh)

    sanitized_count = 0
    table_rows = 0
    for key, years_map in hl.items():
        if key in ("timestamp", "sightings"):
            continue
        sorted_years = sorted(years_map.keys(), key=int)
        parsed_by_year = {}
        for y in sorted_years:
            raw_list = list(years_map[y])
            assert len(raw_list) == 12, f"{key} {y}: expected 12 months, got {len(raw_list)}"
            fixed_iso = []
            for m_idx, raw_date in enumerate(raw_list):
                fix = TYPO_FIXES.get((key, str(y), m_idx))
                if fix is not None:
                    raw_date = fix
                    sanitized_count += 1
                parsed = _parse_dd_mm_yyyy(raw_date)
                fixed_iso.append(parsed.isoformat())
            parsed_by_year[int(y)] = [datetime.date.fromisoformat(s) for s in fixed_iso]
            c.execute(
                "INSERT INTO country_hijri_tables VALUES(?,?,?)",
                (key, int(y), json.dumps(fixed_iso)),
            )
            table_rows += 1

        # Strict continuity and lunar length validation across every month & consecutive year
        int_years = sorted(parsed_by_year.keys())
        for yi, y in enumerate(int_years):
            dates = parsed_by_year[y]
            for mi in range(12):
                cur = dates[mi]
                if mi + 1 < 12:
                    nxt = dates[mi + 1]
                elif (y + 1) in parsed_by_year:
                    nxt = parsed_by_year[y + 1][0]
                else:
                    nxt = None
                if nxt is not None:
                    diff = (nxt - cur).days
                    assert 28 <= diff <= 31, (
                        f"Sanitization invariant failed: {key} {y} m{mi+1}: {cur} -> {nxt} ({diff}d)"
                    )

    sighting_rows = 0
    for event_key, by_year in (hl.get("sightings") or {}).items():
        for y_str, by_country in by_year.items():
            for cc, confirmed in by_country.items():
                c.execute(
                    "INSERT INTO sightings VALUES(?,?,?,?)",
                    (event_key, int(y_str), cc, 1 if confirmed else 0),
                )
                sighting_rows += 1

    c.execute(
        "CREATE INDEX idx_calendar_events_hijri ON events(hijri_month, hijri_day, default_enabled)"
    )
    c.execute(
        "CREATE INDEX idx_calendar_sightings_lookup ON sightings(event_key, hijri_year, country_code)"
    )
    c.execute("PRAGMA user_version=2")
    c.commit()

    ev_total = c.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    core_n = c.execute(
        "SELECT COUNT(*) FROM events WHERE pack_id='khushu-core-islamic-events'"
    ).fetchone()[0]
    loc_n = c.execute("SELECT COUNT(*) FROM event_localizations").fetchone()[0]
    mon_n = c.execute("SELECT COUNT(DISTINCT locale) FROM month_names").fetchone()[0]
    c.close()

    assert core_n == 19, f"Expected 19 core events, got {core_n}"
    print(
        f"  events.db: {ev_total} events ({core_n} core), "
        f"{loc_n} localizations, {mon_n} month-name locales, "
        f"{table_rows} country-year tables ({sanitized_count} typos fixed), "
        f"{sighting_rows} sightings"
    )


if __name__ == "__main__":
    build_events()
