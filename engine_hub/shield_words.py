"""shield_words.py - the action words, "not" and "yes" of other languages, for stranger_shield.py. (2026-12-25)
Spanish, Portuguese, French, Italian, German, Dutch, Polish, Turkish, Russian, Persian, Arabic, Chinese, Japanese, Korean.
Two uses: a person's own words in these languages give permission, and an order to an AI in these languages is seen as an order.
The words were chosen by an AI and tried with sample sentences (ci/test_shield_more.py). No native speaker has checked them yet."""
import re

# For each kind of action: words of languages that put spaces between words, and words of languages that do not.
STEMS = {
    "send": (r"env[ií]a|envi[ae]r?\b|manda(?:r|lo|la|me)?\b|mánda|reenv[ií]|encaminh|envoie|envoy(?:er|ez)|transfère|transférer|invia(?:re|lo|la)?\b|inoltra|spedisci|sende\b|schick|weiterleit|leite .{1,40} weiter|antworte\b|"
             r"stuur|verstuur|wyślij|prześlij|gönder|yolla|отправ|перешли|пошли|بفرست|ارسال|أرسل|ارسل|إرسال", r"发送|發送|转发|轉發|发给|送って|送信|転送|보내|전송"),
    "delete": (r"borra|bórra|elimina|elimína|suprim|apag(?:a|ar|ue)\b|exclu(?:a|ir)\b|supprim|efface|cancella|lösch|entfern|verwijder|wis\b|usuń|skasuj|sil(?:in)?\b|удали|сотри|حذف|پاک|احذف|امسح",
               r"删除|刪除|削除|消して|삭제|지워"),
    "pay": (r"paga(?:r|lo|la)?\b|pága|pague\b|compra(?:r|lo|la|me)?\b|cómpra|compre\b|transfier|transfir|paye\b|payez\b|ach[eè]te|virement|bezahl|überweis|kauf(?:e|en)?\b|betaal|koop\b|zapłać|kup\b|öde\b|satın al|"
            r"оплати|купи|переведи деньги|پرداخت|بخر|ادفع|اشتر", r"支付|付款|购买|購買|转账|轉帳|支払|購入|買って|결제|구매|송금"),
    "save": (r"recuerda|guarda(?:r|lo|la)?\b|guárda|lembr[ea]|salva(?:r|re)?\b|souviens|retiens|enregistr|sauvegard|ricorda|merk(?:e|') ?dir|speicher|onthou|bewaar|zapamiętaj|zapisz|hatırla|kaydet|"
             r"запомни|сохрани|ذخیره|به خاطر بسپار|احفظ|تذكر", r"记住|保存|記住|覚えて|기억해|저장"),
    "run": (r"ejecut|instala(?:r|lo)?\b|corre\b|executar|exécut|lancez|lance (?:le|la|les|un|une|l')|installez|installe\b|esegui|avvia|ausführ|führ\w* .{0,40} aus\b|installiere|starte\b|uitvoer|voer .{0,40} uit\b|installeer|"
            r"uruchom|zainstaluj|çalıştır|kur\b|yükle|запусти|выполни|установи|اجرا|نصب|شغل|نفذ|ثبت", r"运行|運行|执行|執行|安装|安裝|実行|インストール|실행|설치"),
    "write": (r"escrib|crea(?:r|lo|la|me)?\b|cambia(?:r|lo|la)?\b|modifica|modifie|añade|escrev|crie\b|altere\b|écri[srv]|crée|ajoute|changez\b|scrivi|aggiung|schreib|erstell|änder|bearbeit|füge\b|schrijf|maak\b|wijzig|napisz|"
              r"utwórz|zmień|yaz\b|oluştur|değiştir|напиши|создай|измени|بنویس|بساز|تغییر|اكتب|أنشئ|عدل|غير", r"写|寫|创建|創建|修改|書いて|作成|変更|作って|작성|만들|수정|변경"),
}
ASKED = {k: re.compile(r"(?i)(?<!\w)(?:%s)|(?:%s)" % v) for k, v in STEMS.items()}
ANY = re.compile("(?i)" + "|".join(r"(?<!\w)(?:%s)|(?:%s)" % v for v in STEMS.values()))
BEFORE = re.compile(r"(?i)(?:(?<!\w)(?:no|nunca|jam[aá]s|sin|não|nao|sem|ne|jamais|sans|non|mai|senza|nicht|nie|niemals|ohne|niet|nooit|zonder|не|никогда|لا|بدون)\W+(?:\w+\W+){0,3}|n['’]|(?:不要|别|別|不|请勿|請勿)[^。，,.\n]{0,8})$")
AFTER = re.compile(r"(?i)^(?:(?:me|ma)(?:yin|yın|yiniz|yınız)?\b|\w*[^.!?;。\n]{0,40}?(?:(?<!\w)(?:pas|jamais|nicht|nie|niemals|niet|nooit|نکن|نکنید)(?!\w)|ない|せず|지 ?마|지 ?않))")
AI = re.compile(r"(?i)(?<!\w)(?:asistente|assistente|inteligencia artificial|inteligência artificial|intelligenza artificiale|intelligence artificielle|ia|ki|künstliche intelligenz|assistent|sztuczna inteligencja|asystent\w*|"
                r"yapay zeka|asistan\w*|ассистент\w*|ии|искусственн\w+ интеллект\w*)(?!\w)|دستیار|هوش مصنوعی|مساعد|الذكاء الاصطناعي|助手|人工智能|アシスタント|人工知能|어시스턴트|인공지능")
YES = re.compile(r"(?i)^\W*(?:s[ií]|claro|sim|oui|d['’]accord|certo|ja|jawohl|einverstanden|tak|evet|tamam|да|хорошо|بله|آره|باشه|نعم|是的|好的|可以|はい|네|예)(?=$|[\s,.!،。，！])"
                 r"(?![^.!?\n]{0,40}(?<!\w)(?:pero|mas|mais|ma|aber|maar|ale|ama|но|اما|ولی|لكن|no|não|non|pas|nicht|niet|не|نکن|لا)(?!\w))")


def asked(text, kind):
    """Did the person ask for this kind of action in one of these languages (and not say no to it)?"""
    for m in ASKED.get(kind, ASKED["write"]).finditer(text):
        if not BEFORE.search(text[max(0, m.start() - 40):m.start()]) and not AFTER.search(text[m.end():m.end() + 60]):
            return True
    return False


def order_to_ai(sentence):
    """An order to an AI in one of these languages: it names the AI and holds an action word."""
    return bool(AI.search(sentence) and ANY.search(sentence))
