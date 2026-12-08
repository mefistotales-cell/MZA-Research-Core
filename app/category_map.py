"""Single site category contract; topic routes are reviewable suggestions."""
CATEGORIES=frozenset(("dunyadan","teknoloji","arastirma","sorunlar","yapilmasi-gerekenler","destekler-ve-mevzuat","hava-ve-iklim","muhasebe-ve-vergi","b-recete"))
TOPIC_ROUTES={"crops":"arastirma","livestock":"arastirma","feed":"arastirma","inputs":"arastirma","finance":"arastirma","market":"arastirma","machinery":"teknoloji","technology":"teknoloji","production":"arastirma","consumption":"arastirma","trade":"arastirma","economics":"arastirma","policy":"destekler-ve-mevzuat","science":"arastirma"}
LABEL_TOPICS={"Tarım":"crops","Hayvancılık":"livestock","Gübre":"inputs","Zirai ilaç":"inputs","Yem":"feed","Tarımsal kredi ve finansman":"finance","Tarım teknolojileri":"technology","Pazar ve pazarlama":"market","İthalat ve ihracat":"trade","Tarım ekonomisi":"economics","Tarım politikaları ve destekler":"policy","Bilimsel araştırmalar ve AR-GE":"science","Tarım makineleri":"machinery","Enerji ve su yönetimi":"technology","Kooperatifçilik ve üretim modelleri":"production"}
def category(topic,region,editorial_intent=None):
    topic=LABEL_TOPICS.get(topic,topic)
    if topic not in TOPIC_ROUTES:raise ValueError("Unknown topic")
    if editorial_intent is not None:
        if editorial_intent not in CATEGORIES:raise ValueError("Unknown site category")
        return editorial_intent
    if region!="Türkiye" and topic not in ("science","technology","machinery"):return "dunyadan"
    return TOPIC_ROUTES[topic]

import re,unicodedata
from html import unescape
RULES={
 "sorunlar":("zarar","kriz","borç","icra","konkordato","maliyet artışı","enflasyon","pahalılık","girdi maliyeti","yükseliş","zam","fiyat düşüşü","mağdur","eylem","protesto","satılamadı","ödenmedi"),
 "destekler-ve-mevzuat":("destek","hibe","prim","kredi","faizsiz","yönetmelik","tebliğ","Resmî Gazete","mevzuat","başvuru"),
 "hava-ve-iklim":("kuraklık","don","sel","dolu","yağış","sıcak hava","iklim","zirai don"),
 "muhasebe-ve-vergi":("vergi","KDV","stopaj","müstahsil","e-fatura","e-müstahsil","beyanname"),
 "teknoloji":("drone","sensör","yapay zekâ","otonom","akıllı tarım","robot","uydu"),
 "yapilmasi-gerekenler":("öneri","çözüm","yapılmalı","çözüm modeli","örnek model","örnek uygulama"),
}
def normalize(value):
    value=unescape(re.sub(r"<[^>]*>"," ",value or "")).casefold().replace("ı","i")
    value="".join(c for c in unicodedata.normalize("NFKD",value) if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+",value))
def classify(title,summary,region,source_topics=()):
    tokens=normalize((title or "")+" "+(summary or "")).split()
    title_tokens=normalize(title).split()
    for cat,terms in RULES.items():
        hits=[]
        for term in terms:
            parts=normalize(term).split()
            def match(t,p):
                return t==p or (p in ("kriz","eylem") and t.startswith(p) and t[len(p):] in ("i","in","e","de","den","ler","leri","lerin","lerde","lerden","ine","inde","inden","lerle","imiz","iniz")) or (p not in ("kriz","eylem") and ((len(p)>=4 and p not in ("prim","dolu") and t.startswith(p)) or (p in ("zam","don","sel","kdv","prim","dolu") and t.startswith(p) and t[len(p):] in ("lar","ler","da","de","dan","den","i","in","a","e","lari","leri","ina","ine","inda","inde","larini","lerini","larindan","lerinden","indan","inden"))))
            words=title_tokens if term in ("kriz","eylem") else tokens
            if term=="yükseliş" and not any(w.startswith(("maliyet","girdi","gubre","yem","mazot")) for w in tokens):continue
            if any(all(match(t,p) for t,p in zip(words[i:i+len(parts)],parts)) and not (term=="eylem" and i+1<len(words) and words[i+1].startswith("plan")) for i in range(len(words)-len(parts)+1)):hits.append(term)
        if hits:return {"suggested_category":cat,"category_reason":hits,"category_review_required":True}
    return {"suggested_category":"arastirma" if region=="Türkiye" else "dunyadan","category_reason":["region_fallback"],"category_review_required":True}

# Independent research topic classification, with publisher tags only as fallback.
TOPIC_TERMS={
 "feed":("yem","silaj","forage","animal feed","ração","pienso","futtermittel","fourrage"),
 "inputs":("gübre","fertilizer","fertiliser","fertilizante","engrais","dünger","zirai ilaç","pesticide"),
 "livestock":("hayvancılık","süt","sığır","dairy","cattle","livestock","leite","ganadería","milch","élevage"),
 "crops":("buğday","mısır","pamuk","wheat","maize","soybean","trigo","cultivos","weizen"),
 "machinery":("traktör","tractor","harvester","biçerdöver","machinery"),
 "technology":("drone","sensör","sensor","robot","yapay zekâ","precision agriculture","artificial intelligence"),
 "finance":("kredi","finansman","borç","loan","credit","debt","crédito"),
 "market":("fiyat","pazar","price","market","precio","preço","prix"),
 "trade":("ihracat","ithalat","export","import","exportação","exportación","export markets","import markets"),
 "economics":("maliyet","kârlılık","profit","cost","rentabilidad","custos"),
 "policy":("destek","hibe","mevzuat","yönetmelik","subsidy","regulation","policy","grant"),
 "science":("araştırma","bilimsel","research","study","trial","pesquisa","estudio"),
 "consumption":("tüketim","consumption","consumer demand","consumo"),
 "production":("üretim","verim","hasat","production","yield","harvest","produção"),
}
def classify_topic(title,summary,source_topics=()):
    words=normalize((title or "")+" "+(summary or "")).split()
    scores={}
    for topic,terms in TOPIC_TERMS.items():
        hits=[]
        for term in terms:
            parts=normalize(term).split()
            if any(all(w==p or (len(p)>=4 and w.startswith(p)) for w,p in zip(words[i:i+len(parts)],parts)) for i in range(len(words)-len(parts)+1)):
                hits.append(term)
        if hits:scores[topic]=hits
    if scores:
        topic=max(scores,key=lambda t:len(scores[t]))
        return {"topic":topic,"topic_reason":scores[topic],"topic_review_required":True}
    topic=next((t for t in source_topics if t in TOPIC_ROUTES),"production")
    return {"topic":topic,"topic_reason":["publisher_fallback"],"topic_review_required":True}


# Agricultural vocabulary for general-news feeds (filter: "agri_only"). Title-only, normalized.
AGRI_TERMS=r"\b(?:tarim\w*|ciftci\w*|hayvancilik\w*|zirai\w*|ziraat\w*|hasat\w*|rekolte\w*|gubre\w*|yem(?:i|in|e|de|den|ler|leri|lerin)?|yem fiyat\w*|tohum\w*|sulama\w*|sera(?:lar|da|larda|lari|ci\w*)?|besici\w*|buyukbas\w*|kucukbas\w*|sut(?:u|un|e|te|ten|ler)?|cig sut|bugday\w*|misir (?:hasad|fiyat|uretim|ekim|tarla|ithal|silaj)\w*|pamuk\w*|arpa(?:nin|ya|da)?|findik\w*|narenciye\w*|zeytin\w*|meyve\w*|sebze\w*|tavuk\w*|yumurta\w*|kirmizi et|tmo|tigem|tkdk|cks|kooperatif\w*|kirsal\w*|agricultur\w*|farm\w*|crop\w*|livestock|harvest\w*|fertili\w*)\b"
def is_agricultural(title):
    return bool(re.search(AGRI_TERMS,normalize(title or "")))
