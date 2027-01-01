"""Language registry and starter phrase translations for the Language lab.

Spanish stays the full 33-phrase course in :mod:`offgrid.phrasebook`.  Other
languages get an honest starter set: only the base phrase ids with a checked
translation are listed here, and every missing phrase is reported as a
coverage gap.  The text is local data only; no model, network or account is
used at runtime.

Each language entry has this shape::

    {
        "code": "fr",
        "name": "French",
        "native_name": "Français",
        "direction": "ltr",              # "rtl" for Arabic and Urdu
        "content_status": "starter-set-dictionary-checked",
        "review_note": "...",            # honesty note for the source panel
        "phrases": {
            "help": {"text": "...", "say": "...", "note": "..."},
            ...
        },
    }
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

STARTER_PHRASE_IDS: Tuple[str, ...] = (
    "help",
    "i-need-help",
    "call-ambulance",
    "doctor",
    "hospital",
    "medicine",
    "food",
    "water",
    "lost",
    "careful",
    "do-not-enter",
    "speak-english",
)

LANGUAGES: Tuple[Dict[str, Any], ...] = (
    {
        "code": "es",
        "name": "Spanish",
        "native_name": "Español",
        "direction": "ltr",
        "content_status": "phrasebook-reviewed",
        "review_note": "Human-written OffGrid phrasebook, reviewed 2026-12-30.",
        "phrases": {},
    },
    {'code': 'zh',
     'name': 'Mandarin Chinese',
     'native_name': '中文',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Mandarin Chinese starter set checked against dictionaries and reference guides. Not '
                    'reviewed by a native speaker; voice playback, speech recognition and model translation are '
                    'unverified roadmap items.',
     'phrases': {'help': {'text': '救命！', 'say': 'jyoh-ming'},
                 'i-need-help': {'text': '我需要帮助。', 'say': 'woh shyoo-yow bahng-joo'},
                 'call-ambulance': {'text': '叫救护车。', 'say': 'jyow jyoh-hoo-chuh'},
                 'doctor': {'text': '我需要医生。', 'say': 'woh shyoo-yow ee-shung'},
                 'hospital': {'text': '医院在哪里？', 'say': 'ee-ywen dzai nah-lee'},
                 'medicine': {'text': '我需要药。', 'say': 'woh shyoo-yow yow'},
                 'food': {'text': '我需要食物。', 'say': 'woh shyoo-yow shir-woo'},
                 'water': {'text': '哪里可以找到饮用水？', 'say': 'nah-lee kuh-yee jow-dow yeen-yong-shway'},
                 'lost': {'text': '我迷路了。', 'say': 'woh mee-loo luh'},
                 'careful': {'text': '小心！', 'say': 'shyow-shin'},
                 'do-not-enter': {'text': '不要进入。', 'say': 'boo-yow jeen-roo'},
                 'speak-english': {'text': '你会说英语吗？', 'say': 'nee hway shwaw ying-yoo mah'}}},
    {'code': 'hi',
     'name': 'Hindi',
     'native_name': 'हिन्दी',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Hindi starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': 'बचाओ!', 'say': 'buh-CHOW'},
                 'i-need-help': {'text': 'मुझे मदद चाहिए।', 'say': 'moo-jhay muh-dud chah-hee-ay'},
                 'call-ambulance': {'text': 'एम्बुलेंस बुलाइए!', 'say': 'em-boo-lens boo-lye-ay'},
                 'doctor': {'text': 'मुझे डॉक्टर की ज़रूरत है।', 'say': 'moo-jhay dok-tur kee zuh-roo-rut hai'},
                 'hospital': {'text': 'अस्पताल कहाँ है?', 'say': 'us-puh-taal kuh-haan hai'},
                 'medicine': {'text': 'मुझे दवा चाहिए।', 'say': 'moo-jhay duh-waa chah-hee-ay'},
                 'food': {'text': 'मुझे खाना चाहिए।', 'say': 'moo-jhay khaa-naa chah-hee-ay'},
                 'water': {'text': 'पीने का पानी कहाँ मिलेगा?', 'say': 'pee-nay kaa paa-nee kuh-haan mi-lay-gaa'},
                 'lost': {'text': 'मैं खो गया हूँ।',
                          'say': 'main kho guh-yaa hoon',
                          'note': 'Female speaker: मैं खो गई हूँ (main kho guh-ee hoon).'},
                 'careful': {'text': 'सावधान!', 'say': 'saav-dhaan'},
                 'do-not-enter': {'text': 'अंदर न जाएँ।',
                                  'say': 'un-dur nuh jaa-ain',
                                  'note': 'Sign form: प्रवेश न करें.'},
                 'speak-english': {'text': 'क्या आप अंग्रेज़ी बोलते हैं?',
                                   'say': 'kyaa aap un-gray-zee bol-tay hain',
                                   'note': 'Female speaker: बोलती हैं (bol-tee hain).'}}},
    {'code': 'fr',
     'name': 'French',
     'native_name': 'Français',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'French starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': 'Au secours !', 'say': 'oh suh-KOOR'},
                 'i-need-help': {'text': "J'ai besoin d'aide.", 'say': 'zhay buh-ZWAHN ded'},
                 'call-ambulance': {'text': 'Appelez une ambulance.', 'say': 'ah-play ewn ahm-bew-LAHNS'},
                 'doctor': {'text': "J'ai besoin d'un médecin.", 'say': 'zhay buh-ZWAHN duhn mayd-SAHN'},
                 'hospital': {'text': "Où est l'hôpital ?", 'say': 'oo eh loh-pee-TAHL'},
                 'medicine': {'text': "J'ai besoin de médicaments.",
                              'say': 'zhay buh-ZWAHN duh may-dee-kah-MAHN'},
                 'food': {'text': "J'ai besoin de nourriture.", 'say': 'zhay buh-ZWAHN duh noo-ree-TEWR'},
                 'water': {'text': "Où puis-je trouver de l'eau potable ?",
                           'say': 'oo pwee-zhuh troo-VAY duh loh poh-TAH-bluh'},
                 'lost': {'text': 'Je suis perdu.',
                          'say': 'zhuh swee pehr-DEW',
                          'note': 'Female speaker: Je suis perdue.'},
                 'careful': {'text': 'Attention !', 'say': 'ah-tahn-SYOHN'},
                 'do-not-enter': {'text': 'Ne pas entrer.', 'say': 'nuh pahz ahn-TRAY'},
                 'speak-english': {'text': 'Parlez-vous anglais ?', 'say': 'par-lay-voo ahn-GLEH'}}},
    {'code': 'ar',
     'name': 'Arabic',
     'native_name': 'العربية',
     'direction': 'rtl',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Arabic starter set checked against dictionaries and reference guides; uses Modern Standard '
                    'Arabic. Not reviewed by a native speaker; voice playback, speech recognition and model '
                    'translation are unverified roadmap items.',
     'phrases': {'help': {'text': 'النجدة!', 'say': 'an-NAJ-dah'},
                 'i-need-help': {'text': 'أحتاج إلى مساعدة.', 'say': 'ah-TAJ ee-la moo-SAH-ah-dah'},
                 'call-ambulance': {'text': 'اتصل بالإسعاف!',
                                    'say': 'it-TA-sil bil-is-AAF',
                                    'note': 'Female: اتصلي. Plural: اتصلوا.'},
                 'doctor': {'text': 'أحتاج إلى طبيب.', 'say': 'ah-TAJ ee-la ta-BEEB'},
                 'hospital': {'text': 'أين المستشفى؟', 'say': 'AY-na al-moos-TASH-fa'},
                 'medicine': {'text': 'أحتاج إلى دواء.', 'say': 'ah-TAJ ee-la da-WAA'},
                 'food': {'text': 'أحتاج إلى طعام.', 'say': 'ah-TAJ ee-la ta-AAM'},
                 'water': {'text': 'أين أجد مياه الشرب؟', 'say': 'AY-na A-jee-doo mi-YAH ash-shurb'},
                 'lost': {'text': 'أنا تائه.',
                          'say': 'A-na TAA-ih',
                          'note': 'Female speaker: أنا تائهة (A-na TAA-ih-ah).'},
                 'careful': {'text': 'انتبه!', 'say': 'in-TA-bih', 'note': 'Female: انتبهي. Plural: انتبهوا.'},
                 'do-not-enter': {'text': 'لا تدخل.', 'say': 'la TAD-khool', 'note': 'Female: لا تدخلي.'},
                 'speak-english': {'text': 'هل تتحدث الإنجليزية؟',
                                   'say': 'hal ta-ta-HAD-dath al-in-jlee-ZEE-ya',
                                   'note': 'Female: هل تتحدثين الإنجليزية؟'}}},
    {'code': 'bn',
     'name': 'Bengali',
     'native_name': 'বাংলা',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Bengali starter set checked against dictionaries and reference guides; water wording uses '
                    'West Bengal usage. Not reviewed by a native speaker; voice playback, speech recognition and '
                    'model translation are unverified roadmap items.',
     'phrases': {'help': {'text': 'বাঁচাও!',
                          'say': 'BAH-chow',
                          'note': 'Polite form: সাহায্য করুন! (SHAH-haj-joh ko-roon).'},
                 'i-need-help': {'text': 'আমার সাহায্য দরকার।', 'say': 'AH-mar SHAH-haj-joh DOR-kar'},
                 'call-ambulance': {'text': 'অ্যাম্বুলেন্স ডাকুন!', 'say': 'AM-byoo-lens DAH-koon'},
                 'doctor': {'text': 'আমার ডাক্তার দরকার।', 'say': 'AH-mar DAK-tar DOR-kar'},
                 'hospital': {'text': 'হাসপাতাল কোথায়?', 'say': 'HASH-pa-tal KO-thay'},
                 'medicine': {'text': 'আমার ওষুধ দরকার।', 'say': 'AH-mar OH-shudh DOR-kar'},
                 'food': {'text': 'আমার খাবার দরকার।', 'say': 'AH-mar KHAH-bar DOR-kar'},
                 'water': {'text': 'পান করার পানি কোথায় পাব?',
                           'say': 'PAAN KOH-rar PAH-nee KO-thay PAH-bo',
                           'note': 'West Bengal uses জল for water.'},
                 'lost': {'text': 'আমি হারিয়ে গেছি।', 'say': 'AH-mee HAH-ree-yay GAY-chee'},
                 'careful': {'text': 'সাবধান!', 'say': 'SHAB-dhan'},
                 'do-not-enter': {'text': 'ভিতরে যাবেন না।', 'say': 'BHI-to-ray JAH-ben NAH'},
                 'speak-english': {'text': 'আপনি কি ইংরেজি বলেন?', 'say': 'AP-nee kee ING-reh-jee BO-len'}}},
    {'code': 'pt',
     'name': 'Portuguese',
     'native_name': 'Português',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Brazilian Portuguese starter set checked against dictionaries and reference guides. Not '
                    'reviewed by a native speaker; voice playback, speech recognition and model translation are '
                    'unverified roadmap items.',
     'phrases': {'help': {'text': 'Socorro!', 'say': 'soh-KOH-roo'},
                 'i-need-help': {'text': 'Preciso de ajuda.', 'say': 'preh-SEE-zoo duh ah-ZHOO-dah'},
                 'call-ambulance': {'text': 'Chame uma ambulância.', 'say': 'SHAH-mee OO-mah ahm-boo-LAHN-syah'},
                 'doctor': {'text': 'Preciso de um médico.', 'say': 'preh-SEE-zoo duh oom MEH-jee-koo'},
                 'hospital': {'text': 'Onde fica o hospital?', 'say': 'OHN-jee FEE-kah oo ohs-pee-TAW'},
                 'medicine': {'text': 'Preciso de remédio.', 'say': 'preh-SEE-zoo duh heh-MEH-joo'},
                 'food': {'text': 'Preciso de comida.', 'say': 'preh-SEE-zoo duh koh-MEE-dah'},
                 'water': {'text': 'Onde posso conseguir água potável?',
                           'say': 'OHN-jee POH-soo kon-seh-GEER AH-gwah poh-TAH-veh-oo'},
                 'lost': {'text': 'Estou perdido.',
                          'say': 'ehs-TOH pehr-JEE-doo',
                          'note': 'Female speaker: Estou perdida.'},
                 'careful': {'text': 'Cuidado!', 'say': 'kwee-DAH-doo'},
                 'do-not-enter': {'text': 'Não entre.', 'say': 'nowhn EHN-tree'},
                 'speak-english': {'text': 'Você fala inglês?', 'say': 'voh-SEH FAH-lah een-GLEHS'}}},
    {'code': 'ru',
     'name': 'Russian',
     'native_name': 'Русский',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Russian starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': 'Помогите!', 'say': 'puh-muh-GEE-tye'},
                 'i-need-help': {'text': 'Мне нужна помощь.', 'say': 'mnye noozh-NAH POH-muhshch'},
                 'call-ambulance': {'text': 'Вызовите скорую помощь!',
                                    'say': 'VY-zuh-vee-tye SKOH-roo-yoo POH-muhshch'},
                 'doctor': {'text': 'Мне нужен врач.', 'say': 'mnye NOO-zhen VRACH'},
                 'hospital': {'text': 'Где больница?', 'say': "gdye bal'-NEE-tsah"},
                 'medicine': {'text': 'Мне нужно лекарство.', 'say': 'mnye NOOZH-nuh lee-KAR-stvuh'},
                 'food': {'text': 'Мне нужна еда.', 'say': 'mnye noozh-NAH yeh-DAH'},
                 'water': {'text': 'Где можно взять питьевую воду?',
                           'say': "gdye MOHZH-nuh vzyat' peet'-YEH-voo-yoo VOH-doo"},
                 'lost': {'text': 'Я заблудился.',
                          'say': 'ya zuh-bloo-DEEL-sya',
                          'note': "Female speaker: Я заблудилась (ya zuh-bloo-DEE-las')."},
                 'careful': {'text': 'Осторожно!', 'say': 'uh-stuh-ROZH-nuh'},
                 'do-not-enter': {'text': 'Не входить.', 'say': "nye fkhuh-DEET'"},
                 'speak-english': {'text': 'Вы говорите по-английски?',
                                   'say': 'vy guh-vuh-REE-tye puh-uhn-GLEE-skee'}}},
    {'code': 'de',
     'name': 'German',
     'native_name': 'Deutsch',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'German starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': 'Hilfe!', 'say': 'HIL-fuh'},
                 'i-need-help': {'text': 'Ich brauche Hilfe.', 'say': 'ikh BROW-khuh HIL-fuh'},
                 'call-ambulance': {'text': 'Rufen Sie einen Krankenwagen!',
                                    'say': 'ROO-fen zee EYE-nen KRANK-en-vah-gen'},
                 'doctor': {'text': 'Ich brauche einen Arzt.', 'say': 'ikh BROW-khuh EYE-nen ARTST'},
                 'hospital': {'text': 'Wo ist das Krankenhaus?', 'say': 'voh ist das KRANK-en-hows'},
                 'medicine': {'text': 'Ich brauche Medizin.', 'say': 'ikh BROW-khuh meh-dee-TSEEN'},
                 'food': {'text': 'Ich brauche Essen.', 'say': 'ikh BROW-khuh ESS-en'},
                 'water': {'text': 'Wo bekomme ich Trinkwasser?', 'say': 'voh buh-KOM-muh ikh TRINK-vah-ser'},
                 'lost': {'text': 'Ich habe mich verlaufen.', 'say': 'ikh HAH-buh mikh fehr-LOW-fen'},
                 'careful': {'text': 'Vorsicht!', 'say': 'FOR-zikht'},
                 'do-not-enter': {'text': 'Nicht betreten!', 'say': 'nikht buh-TRAY-ten'},
                 'speak-english': {'text': 'Sprechen Sie Englisch?', 'say': 'SHPREKH-en zee ENG-lish'}}},
    {'code': 'ja',
     'name': 'Japanese',
     'native_name': '日本語',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Japanese starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': '助けて！', 'say': 'tah-soo-keh-teh'},
                 'i-need-help': {'text': '助けが必要です。', 'say': 'tah-soo-keh gah hee-tsoo-yoh deh-soo'},
                 'call-ambulance': {'text': '救急車を呼んでください。', 'say': 'kyoo-kyoo-shah oh yohn-deh koo-dah-sigh'},
                 'doctor': {'text': '医者が必要です。', 'say': 'ee-shah gah hee-tsoo-yoh deh-soo'},
                 'hospital': {'text': '病院はどこですか？', 'say': 'byoh-een wah doh-koh deh-soo kah'},
                 'medicine': {'text': '薬が必要です。', 'say': 'koo-soo-ree gah hee-tsoo-yoh deh-soo'},
                 'food': {'text': '食べ物が必要です。', 'say': 'tah-beh-moh-noh gah hee-tsoo-yoh deh-soo'},
                 'water': {'text': '飲み水はどこで手に入りますか？',
                           'say': 'noh-mee-mee-zoo wah doh-koh deh teh nee high-ree-mahs kah'},
                 'lost': {'text': '道に迷いました。', 'say': 'mee-chee nee mah-yoy-mah-shee-tah'},
                 'careful': {'text': '気をつけて！', 'say': 'kee oh tsoo-keh-teh'},
                 'do-not-enter': {'text': '入ってはいけません。', 'say': 'hah-eet-teh wah ee-keh-mah-sen'},
                 'speak-english': {'text': '英語を話せますか？', 'say': 'ay-goh oh hah-nah-seh-mahs kah'}}},
    {'code': 'it',
     'name': 'Italian',
     'native_name': 'Italiano',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Italian starter set checked against dictionaries and reference guides; uses the polite Lei '
                    'form. Not reviewed by a native speaker; voice playback, speech recognition and model '
                    'translation are unverified roadmap items.',
     'phrases': {'help': {'text': 'Aiuto!', 'say': 'ah-YOO-toh'},
                 'i-need-help': {'text': 'Ho bisogno di aiuto.', 'say': 'oh bee-ZOH-nyoh dee ah-YOO-toh'},
                 'call-ambulance': {'text': "Chiamate un'ambulanza!",
                                    'say': 'kyah-MAH-teh oon ahm-boo-LAHN-tsah'},
                 'doctor': {'text': 'Ho bisogno di un medico.', 'say': 'oh bee-ZOH-nyoh dee oon MEH-dee-koh'},
                 'hospital': {'text': "Dov'è l'ospedale?", 'say': 'doh-VEH lohs-peh-DAH-leh'},
                 'medicine': {'text': 'Ho bisogno di medicine.', 'say': 'oh bee-ZOH-nyoh dee meh-dee-CHEE-neh'},
                 'food': {'text': 'Ho bisogno di cibo.', 'say': 'oh bee-ZOH-nyoh dee CHEE-boh'},
                 'water': {'text': 'Dove posso trovare acqua potabile?',
                           'say': 'DOH-veh POS-soh troh-VAH-reh AH-kwah poh-TAH-bee-leh'},
                 'lost': {'text': 'Mi sono perso.',
                          'say': 'mee SOH-noh PEHR-soh',
                          'note': 'Female speaker: Mi sono persa.'},
                 'careful': {'text': 'Attenzione!', 'say': 'aht-ten-TSYOH-neh'},
                 'do-not-enter': {'text': 'Non entrare.', 'say': 'non en-TRAH-reh'},
                 'speak-english': {'text': 'Parla inglese?',
                                   'say': 'PAR-lah een-GLEH-zeh',
                                   'note': 'Uses the polite Lei form.'}}},
    {'code': 'ko',
     'name': 'Korean',
     'native_name': '한국어',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Korean starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': '도와주세요!', 'say': 'doh-wah-joo-seh-yoh'},
                 'i-need-help': {'text': '도움이 필요해요.', 'say': 'doh-oo-mee pee-ryo-heh-yoh'},
                 'call-ambulance': {'text': '구급차를 불러 주세요.', 'say': 'koo-geup-chah-reul bool-luh joo-seh-yoh'},
                 'doctor': {'text': '의사가 필요해요.', 'say': 'uee-sah-gah pee-ryo-heh-yoh'},
                 'hospital': {'text': '병원이 어디예요?', 'say': 'byong-won-ee uh-dee-yeh-yoh'},
                 'medicine': {'text': '약이 필요해요.', 'say': 'yah-gee pee-ryo-heh-yoh'},
                 'food': {'text': '음식이 필요해요.', 'say': 'eum-shee-gee pee-ryo-heh-yoh'},
                 'water': {'text': '마실 물은 어디서 구할 수 있나요?',
                           'say': 'mah-shil moo-reun uh-dee-suh koo-hal ssoo in-nah-yoh'},
                 'lost': {'text': '길을 잃었어요.', 'say': 'kee-reul ee-ruh-ssuh-yoh'},
                 'careful': {'text': '조심하세요!', 'say': 'joh-sim-hah-seh-yoh'},
                 'do-not-enter': {'text': '들어가지 마세요.', 'say': 'duh-ruh-gah-jee mah-seh-yoh'},
                 'speak-english': {'text': '영어를 할 수 있어요?', 'say': 'yong-uh-reul hal ssoo ee-ssuh-yoh'}}},
    {'code': 'tr',
     'name': 'Turkish',
     'native_name': 'Türkçe',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Turkish starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': 'İmdat!', 'say': 'eem-DAHT'},
                 'i-need-help': {'text': 'Yardıma ihtiyacım var.', 'say': 'yar-duh-mah eeh-tee-yah-JUHM var'},
                 'call-ambulance': {'text': 'Ambulans çağırın!', 'say': 'ahm-boo-LAHNS chah-uh-RUHN'},
                 'doctor': {'text': 'Bir doktora ihtiyacım var.',
                            'say': 'beer dohk-toh-RAH eeh-tee-yah-JUHM var'},
                 'hospital': {'text': 'Hastane nerede?', 'say': 'hahs-tah-NEH neh-reh-DEH'},
                 'medicine': {'text': 'İlaca ihtiyacım var.', 'say': 'ee-lah-JAH eeh-tee-yah-JUHM var'},
                 'food': {'text': 'Yemeğe ihtiyacım var.', 'say': 'yeh-meh-EH eeh-tee-yah-JUHM var'},
                 'water': {'text': 'İçme suyunu nereden bulabilirim?',
                           'say': 'eech-MEH soo-yoo-NOO neh-reh-DEN boo-lah-bee-LEE-reem'},
                 'lost': {'text': 'Kayboldum.', 'say': 'KYE-bohl-doom'},
                 'careful': {'text': 'Dikkat!', 'say': 'deek-KAHT'},
                 'do-not-enter': {'text': 'İçeri girmeyin!', 'say': 'ee-CHEH-ree geer-MEH-yeen'},
                 'speak-english': {'text': 'İngilizce biliyor musunuz?',
                                   'say': 'een-gee-LEEZ-jeh bee-lee-YOHR moo-soo-NOOZ'}}},
    {'code': 'vi',
     'name': 'Vietnamese',
     'native_name': 'Tiếng Việt',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Vietnamese starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': 'Cứu tôi với!', 'say': 'kew toy vuh-ee'},
                 'i-need-help': {'text': 'Tôi cần giúp đỡ.', 'say': 'toy kuhn zoop duh'},
                 'call-ambulance': {'text': 'Gọi xe cấp cứu!', 'say': 'goy seh kup kew'},
                 'doctor': {'text': 'Tôi cần bác sĩ.', 'say': 'toy kuhn bahk see'},
                 'hospital': {'text': 'Bệnh viện ở đâu?', 'say': 'ben vee-en uh dow'},
                 'medicine': {'text': 'Tôi cần thuốc.', 'say': 'toy kuhn thoo-ok'},
                 'food': {'text': 'Tôi cần thức ăn.', 'say': 'toy kuhn thuk an'},
                 'water': {'text': 'Tôi có thể lấy nước uống ở đâu?',
                           'say': 'toy kaw teh lay nuh-uk oo-ong uh dow'},
                 'lost': {'text': 'Tôi bị lạc.', 'say': 'toy bee lahk'},
                 'careful': {'text': 'Cẩn thận!', 'say': 'kuhn tuhn'},
                 'do-not-enter': {'text': 'Không được vào.', 'say': 'kawng duh-uk vow'},
                 'speak-english': {'text': 'Bạn có nói tiếng Anh không?',
                                   'say': 'bahn kaw noy tee-eng ahn kawng'}}},
    {'code': 'id',
     'name': 'Indonesian',
     'native_name': 'Bahasa Indonesia',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Indonesian starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': 'Tolong!', 'say': 'TOH-long'},
                 'i-need-help': {'text': 'Saya butuh bantuan.', 'say': 'SAH-yah BOO-tooh bahn-TOO-ahn'},
                 'call-ambulance': {'text': 'Panggil ambulans!', 'say': 'PAHNG-geel ahm-boo-lahns'},
                 'doctor': {'text': 'Saya butuh dokter.', 'say': 'SAH-yah BOO-tooh DOK-ter'},
                 'hospital': {'text': 'Di mana rumah sakit?', 'say': 'dee MAH-nah ROO-mah SAH-keet'},
                 'medicine': {'text': 'Saya butuh obat.', 'say': 'SAH-yah BOO-tooh OH-baht'},
                 'food': {'text': 'Saya butuh makanan.', 'say': 'SAH-yah BOO-tooh mah-KAH-nahn'},
                 'water': {'text': 'Di mana saya bisa dapat air minum?',
                           'say': 'dee MAH-nah SAH-yah BEE-sah DAH-paht ah-eer MEE-noom'},
                 'lost': {'text': 'Saya tersesat.', 'say': 'SAH-yah ter-SEH-saht'},
                 'careful': {'text': 'Hati-hati!', 'say': 'HAH-tee HAH-tee'},
                 'do-not-enter': {'text': 'Jangan masuk!', 'say': 'JAHNG-ahn MAH-sook'},
                 'speak-english': {'text': 'Apakah Anda bisa berbahasa Inggris?',
                                   'say': 'ah-PAH-kah AHN-dah BEE-sah ber-bah-HAH-sah EENG-grees'}}},
    {'code': 'ur',
     'name': 'Urdu',
     'native_name': 'اردو',
     'direction': 'rtl',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Urdu starter set checked against dictionaries and reference guides. Not reviewed by a '
                    'native speaker; voice playback, speech recognition and model translation are unverified '
                    'roadmap items.',
     'phrases': {'help': {'text': 'بچاؤ!', 'say': 'buh-CHOW'},
                 'i-need-help': {'text': 'مجھے مدد کی ضرورت ہے۔', 'say': 'moo-jhay muh-dud kee zuh-roo-rut hai'},
                 'call-ambulance': {'text': 'ایمبولینس بلائیں!', 'say': 'em-boo-lens boo-LAA-ain'},
                 'doctor': {'text': 'مجھے ڈاکٹر کی ضرورت ہے۔', 'say': 'moo-jhay DAAK-tar kee zuh-roo-rut hai'},
                 'hospital': {'text': 'ہسپتال کہاں ہے؟', 'say': 'HUS-puh-TAAL kuh-HAAN hai'},
                 'medicine': {'text': 'مجھے دوا کی ضرورت ہے۔', 'say': 'moo-jhay duh-WAA kee zuh-roo-rut hai'},
                 'food': {'text': 'مجھے کھانا چاہیے۔', 'say': 'moo-jhay KHAA-naa chah-hee-yay'},
                 'water': {'text': 'پینے کا پانی کہاں ملے گا؟', 'say': 'PEE-nay kaa PAA-nee kuh-HAAN mi-lay-GAA'},
                 'lost': {'text': 'میں راستہ بھول گیا ہوں۔',
                          'say': 'main RAA-sta BHOOL guh-yaa hoon',
                          'note': 'Female speaker: میں راستہ بھول گئی ہوں (guh-ee hoon).'},
                 'careful': {'text': 'خبردار!', 'say': 'khuh-bur-DAAR'},
                 'do-not-enter': {'text': 'اندر نہ جائیں۔', 'say': 'UN-dar na JAA-ain'},
                 'speak-english': {'text': 'کیا آپ انگریزی بولتے ہیں؟',
                                   'say': 'kyaa aap un-GRAY-zee BOL-tay hain',
                                   'note': 'Female speaker: بولتی ہیں (BOL-tee hain).'}}},
    {'code': 'pl',
     'name': 'Polish',
     'native_name': 'Polski',
     'direction': 'ltr',
     'content_status': 'starter-set-dictionary-checked',
     'review_note': 'Polish starter set checked against dictionaries and reference guides; pan/pani forms used '
                    'for polite address. Not reviewed by a native speaker; voice playback, speech recognition '
                    'and model translation are unverified roadmap items.',
     'phrases': {'help': {'text': 'Pomocy!', 'say': 'poh-MOH-tsih'},
                 'i-need-help': {'text': 'Potrzebuję pomocy.', 'say': 'poh-tcheh-BOO-yeh poh-MOH-tsih'},
                 'call-ambulance': {'text': 'Proszę wezwać karetkę!', 'say': 'PROH-sheh VEZ-vahch kah-RET-keh'},
                 'doctor': {'text': 'Potrzebuję lekarza.', 'say': 'poh-tcheh-BOO-yeh leh-KAH-zhah'},
                 'hospital': {'text': 'Gdzie jest szpital?', 'say': 'g-jeh yest SHPEET-ahl'},
                 'medicine': {'text': 'Potrzebuję leku.', 'say': 'poh-tcheh-BOO-yeh LEH-koo'},
                 'food': {'text': 'Potrzebuję jedzenia.', 'say': 'poh-tcheh-BOO-yeh yeh-DZEH-nyah'},
                 'water': {'text': 'Gdzie mogę dostać wodę pitną?',
                           'say': 'g-jeh MOH-geh DOH-stahch VOH-deh PEET-noh'},
                 'lost': {'text': 'Zgubiłem się.',
                          'say': 'zgoo-BEE-wem sheh',
                          'note': 'Female speaker: Zgubiłam się (zgoo-BEE-wam sheh).'},
                 'careful': {'text': 'Uwaga!', 'say': 'oo-VAH-gah'},
                 'do-not-enter': {'text': 'Nie wchodzić.', 'say': 'nyeh FKHOH-jeetch'},
                 'speak-english': {'text': 'Czy mówi pan po angielsku?',
                                   'say': 'chih MOO-vee pahn poh ahn-GYEL-skoo',
                                   'note': 'To a woman: Czy mówi pani po angielsku? (PAH-nee).'}}},
)

_BY_CODE: Dict[str, Dict[str, Any]] = {item["code"]: item for item in LANGUAGES}


def language_codes() -> Tuple[str, ...]:
    """Return the language codes in course order."""
    return tuple(item["code"] for item in LANGUAGES)


def language_info(code: Any) -> Optional[Dict[str, Any]]:
    """Return one language entry by code, or None for an unknown code."""
    key = str(code or "").strip().lower()
    return _BY_CODE.get(key)


def phrase_entry(code: Any, phrase_id: Any) -> Optional[Dict[str, str]]:
    """Return one starter phrase for a language, or None when not covered."""
    info = language_info(code)
    if not info:
        return None
    entry = (info.get("phrases") or {}).get(str(phrase_id or ""))
    if not isinstance(entry, dict):
        return None
    text = str(entry.get("text") or "").strip()
    say = str(entry.get("say") or "").strip()
    if not text or not say:
        return None
    return {
        "text": text,
        "say": say,
        "note": str(entry.get("note") or "").strip(),
    }


def missing_phrase_ids(code: Any, base_ids: Tuple[str, ...]) -> List[str]:
    """Return base phrase ids that have no checked starter translation."""
    info = language_info(code)
    if not info:
        return list(base_ids)
    if info["code"] == "es":
        return []
    phrases = info.get("phrases") or {}
    missing: List[str] = []
    for phrase_id in base_ids:
        entry = phrases.get(phrase_id)
        if not isinstance(entry, dict):
            missing.append(phrase_id)
            continue
        if not str(entry.get("text") or "").strip() or not str(entry.get("say") or "").strip():
            missing.append(phrase_id)
    return missing


__all__ = [
    "LANGUAGES",
    "STARTER_PHRASE_IDS",
    "language_codes",
    "language_info",
    "missing_phrase_ids",
    "phrase_entry",
]
