/* Interface language. English text is the key; only the other languages need a table.
   Static HTML is translated by walking its text nodes and a few attributes, so the markup stays plain.
   Adding a language = add a table here + an <option> in #uiLang. */
"use strict";

const I18N = {
  tr: {
    // top bar
    "Talk": "Konuş", "Sessions": "Oturumlar", "Memory": "Hafıza", "Settings": "Ayarlar", "Theme": "Tema",
    "Interface language": "Arayüz dili", "Sections": "Bölümler",
    "Midnight": "Gece yarısı", "Sunset": "Gün batımı", "Daylight": "Gündüz",
    // talk screen
    "Live stats": "Canlı göstergeler",
    "Session": "Oturum", "Your words": "Kelimelerin", "Mistakes": "Hatalar", "Tokens": "Token", "Practice total": "Toplam pratik",
    "Length of this session": "Bu oturumun süresi",
    "Words you said this session · your speaking pace in words per minute": "Bu oturumda söylediğin kelimeler · dakikadaki kelime hızın",
    "Mistakes noted this session (see Memory)": "Bu oturumda not edilen hatalar (Hafıza'ya bak)",
    "LLM tokens this session": "Bu oturumdaki LLM token'ları", "All your practice time": "Tüm pratik süren",
    "CPU and memory": "İşlemci ve bellek",
    "Start / end session": "Oturumu başlat / bitir", "Start": "Başla", "End": "Bitir",
    "Press start and just talk.": "Başla'ya bas ve konuş.",
    "Continuing:": "Devam ediliyor:", "start fresh instead": "yeni başla",
    "How fast your partner speaks": "Partnerinin konuşma hızı", "Voice speed": "Ses hızı", "Mic": "Mikrofon",
    "System default": "Sistem varsayılanı", "Allow interrupting": "Sözünü kesebileyim", "Show transcript": "Yazıyı göster",
    "Mute mic": "Mikrofonu kapat", "Unmute mic": "Mikrofonu aç",
    "Your conversation shows up here.": "Konuşman burada görünür.", "Stuck? Type here instead…": "Takıldın mı? Buraya yaz…",
    "Send": "Gönder", "Today's plan": "Bugünün planı", "Appears when a session starts.": "Oturum başlayınca görünür.",
    "What your partner knows": "Partnerinin bildikleri", "Background agents": "Arka plan ajanları", "idle": "boşta",
    "Latency": "Gecikme", "last reply": "son cevap",
    "Connecting…": "Bağlanıyor…", "Disconnected.": "Bağlantı koptu.", "Could not connect to the server.": "Sunucuya bağlanılamadı.",
    "Microphone unavailable ({e}). You can still type.": "Mikrofon kullanılamıyor ({e}). Yine de yazabilirsin.",
    "Microphone unavailable ({e}).": "Mikrofon kullanılamıyor ({e}).",
    "You're speaking…": "Konuşuyorsun…", "Got it…": "Anladım…", "Listening…": "Dinliyorum…",
    "Mic muted. Type below, or unmute.": "Mikrofon kapalı. Aşağıya yaz ya da aç.", "Mic muted.": "Mikrofon kapalı.",
    "Speaking… (just talk to interrupt)": "Konuşuyor… (sözünü kesmek için konuş)", "Thinking…": "Düşünüyor…",
    "Transcribing…": "Yazıya dökülüyor…", "Writing your session summary…": "Oturum özetin yazılıyor…", "Close": "Kapat", "Connection lost. Reconnecting…": "Bağlantı koptu. Yeniden bağlanılıyor…", "Reconnected.": "Yeniden bağlandı.", "Hearing you": "Seni dinliyor", "Waiting for you": "Sözünü bekliyor", "Model": "Model", "Tool": "Araç", "Voice": "Ses",
    "Transcribing what you said…": "Söylediğin yazıya dökülüyor…", "Waiting in case you are not finished…": "Cümleni bitirmedin diye bekliyor…",
    "Waiting for the model…": "Modelin cevabı bekleniyor…", "It is slow: check Settings → Conversation LLM.": "Yavaş: Ayarlar → Conversation LLM'i kontrol et.",
    "Using {name}…": "{name} kullanılıyor…", "Preparing the voice…": "Ses hazırlanıyor…", "The summary took too long. It is still saved in Sessions if it finishes.": "Özet çok uzun sürdü. Biterse Sessions sekmesinde kayıtlı olur.",
    "Go on, I'm listening…": "Devam et, dinliyorum…",
    "No plan (memory off or planner unavailable).": "Plan yok (hafıza kapalı ya da planlayıcı çalışmadı).",
    "Nothing yet. Just chat; it learns as you talk.": "Henüz bir şey yok. Konuş, konuştukça öğrenir.",
    "— continuing previous session —": "— önceki oturuma devam —",
    "Session saved. Press start for a new one.": "Oturum kaydedildi. Yenisi için Başla'ya bas.", "Stopped.": "Durduruldu.",
    "Session ended": "Oturum bitti", "Too short for a summary.": "Özet için çok kısa.", "Session summary": "Oturum özeti",
    "Fix these": "Bunları düzelt", "New words": "Yeni kelimeler", "Next time": "Gelecek sefer",
    "Speech → text": "Ses → yazı", "LLM first token": "LLM ilk token", "First audio ready": "İlk ses hazır", "Whole reply": "Tüm cevap",
    "{w} error: {m}": "{w} hatası: {m}", " — check Settings → Conversation LLM": " — Ayarlar → Konuşma LLM'ine bak",
    " — check Settings → Speech to text": " — Ayarlar → Konuşmadan yazıya bak", " — check Settings → Text to speech": " — Ayarlar → Yazıdan konuşmaya bak",
    "LLM tokens this session\nConversation: {c}\nBackground agents: {a}": "Bu oturumdaki LLM token'ları\nKonuşma: {c}\nArka plan ajanları: {a}",
    "{i} in / {o} out": "{i} giriş / {o} çıkış", " (estimated)": " (tahmini)",
    "CPU: computer {c}%, this app {a}%\nRAM: this app {m} MB; computer {p}% used, {f} MB free\n(bars show the whole computer)":
      "CPU: bilgisayar %{c}, bu uygulama %{a}\nRAM: bu uygulama {m} MB; bilgisayarın %{p}'si dolu, {f} MB boş\n(çubuklar tüm bilgisayarı gösterir)",
    "First, set your LLM in": "Önce LLM'ini ayarla:",
    // sessions
    "New session": "Yeni oturum", "Continue": "Devam et", "Transcript": "Yazı dökümü", "Delete": "Sil",
    "No sessions yet.": "Henüz oturum yok.", "{n} turns": "{n} tur", "You": "Sen",
    "Transcript was deleted (retention) — the summary is kept.": "Yazı dökümü silindi (saklama süresi) — özet duruyor.",
    "Delete this session and its transcript?": "Bu oturum ve yazı dökümü silinsin mi?",
    // memory
    "Export JSON": "JSON dışa aktar", "Delete all transcripts": "Tüm yazı dökümlerini sil", "Delete profile facts": "Profil bilgilerini sil",
    "Delete mistake log": "Hata kaydını sil", "Delete notes": "Notları sil", "Delete vocabulary": "Kelime listesini sil",
    "Delete all sessions": "Tüm oturumları sil", "Reset EVERYTHING": "HER ŞEYİ sıfırla",
    "Progress": "İlerleme", "mistakes per 10 of your turns, by session (lower is better)": "her oturumda, 10 turunda kaç hata (düşük olan iyi)",
    "About you": "Hakkında", "Add a fact about yourself…": "Kendin hakkında bir bilgi ekle…", "Add": "Ekle", "Mistake log": "Hata kaydı",
    "Important things (notes)": "Önemli şeyler (notlar)", "Add a note…": "Not ekle…", "Vocabulary": "Kelimeler",
    "Edit": "Düzenle", "Learned": "Öğrendim", "Undo": "Geri al", "Nothing yet.": "Henüz bir şey yok.", "No mistakes logged.": "Kayıtlı hata yok.",
    "due now": "şimdi", " · review ": " · tekrar: ", "Due for review today: {n}": "Bugün tekrar edilecek: {n}", " · all-time by type: ": " · türe göre tüm zamanlar: ",
    "Talk for a session or two and your trend shows up here.": "Bir iki oturum konuş, gidişatın burada görünür.",
    "{t}: {m} mistakes in {n} turns": "{t}: {n} turda {m} hata",
    "{s} sessions · {t} transcript turns · {f} facts · {m} mistakes · {n} notes · {v} words · {kb} KB · vector search {vs}":
      "{s} oturum · {t} döküm turu · {f} bilgi · {m} hata · {n} not · {v} kelime · {kb} KB · vektör arama {vs}",
    "available": "var", "off": "kapalı", "New value:": "Yeni değer:",
    "{label}? This cannot be undone. (Tip: export first.)": "{label}? Geri alınamaz. (İpucu: önce dışa aktar.)",
    'Type "reset" to confirm': 'Onaylamak için "reset" yaz',
    // settings
    "Save": "Kaydet", "This computer": "Bu bilgisayar", "loading…": "yükleniyor…", "Quick profiles:": "Hızlı profiller:",
    "Light (cloud voice)": "Hafif (bulut ses)", "Balanced (CPU)": "Dengeli (CPU)", "Full local (GPU)": "Tam yerel (GPU)",
    "Cloud STT + Edge TTS. Minimal RAM.": "Bulut STT + Edge TTS. En az RAM.",
    "Local whisper base.en + Kokoro int8 on CPU.": "CPU'da yerel whisper base.en + Kokoro int8.",
    "Local whisper large-v3-turbo on CUDA + Kokoro.": "CUDA'da yerel whisper large-v3-turbo + Kokoro.",
    "Conversation LLM": "Konuşma LLM'i", "OpenAI-compatible": "OpenAI uyumlu", "API key": "API anahtarı",
    "leave empty to keep": "boş bırakırsan aynen kalır", "Temperature": "Sıcaklık", "Max tokens": "Maks. token", "Test": "Test et",
    "Tools": "Araçlar", "things the partner can do mid-conversation: it says what it is doing, runs the tool, then answers": "partnerin konuşma sırasında yapabildikleri: ne yaptığını söyler, aracı çalıştırır, sonra cevaplar",
    "MCP servers": "MCP sunucuları", "Type": "Tür", "Command": "Komut", "Environment (KEY=VALUE per line)": "Ortam değişkenleri (her satıra ANAHTAR=DEĞER)", "add MCP servers (remote HTTP, or a command run inside the container) to bring in more tools": "daha fazla araç için herhangi bir uzak MCP sunucusu (HTTP) ekle",
    "+ Add MCP server": "+ MCP sunucusu ekle", "Refresh tools": "Araçları yenile", "{n} tools available": "{n} araç kullanılabilir", "optional bearer token": "isteğe bağlı bearer token",
    "Providers": "Sağlayıcılar",
    "Background noise filter": "Arka plan gürültü filtresi", "Off": "Kapalı", "Ignore clips that are only noise (recommended)": "Sadece gürültü olan kayıtları yok say (önerilen)",
    "Ignore noise-only clips and clean the audio": "Sadece gürültü olanları yok say ve sesi temizle",
    'Runs on the server CPU (RNNoise, a few % of one core). "Clean" can slightly hurt recognition on very noisy audio; try it if "ignore" is not enough.': 'Sunucu CPU\'sunda çalışır (RNNoise, tek çekirdeğin birkaç yüzdesi). "Temizle" çok gürültülü seslerde tanımayı biraz bozabilir; "yok say" yetmezse dene.', "Text to speech": "Yazıdan konuşmaya", "Local Kokoro (CPU friendly)": "Yerel Kokoro (CPU dostu)",
    "Local Piper (offline, many languages)": "Yerel Piper (çevrimdışı, birçok dil)",
    "Edge online voices (free, no key)": "Edge çevrimiçi sesler (ücretsiz, anahtarsız)", "OpenAI-compatible API": "OpenAI uyumlu API",
    "Speaking speed": "Konuşma hızı", "Voice": "Ses", "int8 (~90 MB, low RAM)": "int8 (~90 MB, az RAM)",
    "First use downloads the model. Kokoro has no Turkish or Arabic voice: use Piper or Edge for those.":
      "İlk kullanımda model iner. Kokoro'da Türkçe ve Arapça ses yok: onlar için Piper ya da Edge kullan.",
    "Offline voices (~60 MB each, downloaded on first use). The list follows the practice language.":
      "Çevrimdışı sesler (her biri ~60 MB, ilk kullanımda iner). Liste pratik diline göre gelir.",
    "Test (plays a sample)": "Test et (örnek çalar)",
    "Conversation": "Sohbet", "Practice language": "Pratik dili", "English": "İngilizce", "Arabic": "Arapça", "Turkish": "Türkçe",
    "Your native language": "Ana dilin", "Partner name": "Partner adı", "Your level": "Seviyen", "Partner persona": "Partner kişiliği",
    "Corrections": "Düzeltmeler", "Natural (rephrase correctly, don't interrupt)": "Doğal (doğrusunu söyleyerek, araya girmeden)",
    "Immediate (correct then continue)": "Hemen (düzelt, sonra devam)", "Only in the end-of-session summary": "Sadece oturum sonu özetinde",
    "Turns kept in context": "Bağlamda tutulan tur sayısı",
    'Wait when I sound unfinished ("…and", "because", a comma)': 'Cümlem yarım kalmış gibiyse bekle ("…ve", "çünkü", virgül)',
    "Extra wait for unfinished sentences (ms)": "Yarım cümlelerde ek bekleme (ms)",
    "Memory & resources": "Hafıza ve kaynaklar", "Memory & background agents on": "Hafıza ve arka plan ajanları açık",
    "Extract every N turns": "Her N turda bir çıkar", "Keep transcripts (days)": "Yazı dökümlerini sakla (gün)",
    "Unload local models after idle (min)": "Boşta kalınca yerel modelleri kapat (dk)", "Low free RAM level (MB)": "Düşük boş RAM sınırı (MB)",
    "Use the Light profile for a session when free RAM is below that (needs a cloud STT key)":
      "Boş RAM bunun altındaysa oturumu Hafif profille çalıştır (bulut STT anahtarı gerekir)",
    "optional, for semantic memory search": "isteğe bağlı, anlamsal hafıza araması için", "Use embeddings": "Embedding kullan",
    "Without embeddings, memory search uses fast full-text search. Keys are stored in:":
      "Embedding yoksa hafıza araması hızlı tam metin aramasıyla yapılır. Anahtarların saklandığı yer:",
    "your OS keychain": "işletim sisteminin anahtar zinciri", "Reset settings to defaults": "Ayarları varsayılana döndür",
    "unsaved changes": "kaydedilmemiş değişiklikler", "saved ✓": "kaydedildi ✓", "saving & testing…": "kaydediliyor ve test ediliyor…",
    'profile "{p}" applied ✓': '"{p}" profili uygulandı ✓',
    "Reset all settings to defaults? (API keys are kept.)": "Tüm ayarlar varsayılana dönsün mü? (API anahtarları kalır.)",
    "saved ({h}) — leave empty to keep": "kayıtlı ({h}) — boş bırakırsan aynen kalır",
    "not set (optional for local servers)": "ayarlı değil (yerel sunucularda isteğe bağlı)",
    '"{m}" only understands English. Switch to "{n}"?': '"{m}" sadece İngilizce anlar. "{n}" modeline geçilsin mi?',
    "{os} · {c} CPU threads · GPU (CUDA): {g} · RAM free {f} MB of {t} MB · app uses {a} MB":
      "{os} · {c} CPU iş parçacığı · GPU (CUDA): {g} · {t} MB RAM'in {f} MB'ı boş · uygulama {a} MB kullanıyor",
    "Local STT installed: {s} · Local TTS installed: {t}": "Yerel STT kurulu: {s} · Yerel TTS kurulu: {t}",
    "yes": "evet", "no": "hayır",
    " — run pip install -r requirements.txt in the project folder, or use the Light profile.":
      " — proje klasöründe pip install -r requirements.txt çalıştır ya da Hafif profili kullan.",
    "Low free RAM: the Light profile is recommended.": "Boş RAM az: Hafif profil önerilir.", "Downloading: ": "İniyor: ",
    // language support card
    "Language support": "Dil desteği", "what each voice engine offers for the practice language": "ses motorlarının pratik dili için sundukları",
    "Speech to text · local Whisper": "Konuşmadan yazıya · yerel Whisper", "Speech to text · cloud API": "Konuşmadan yazıya · bulut API",
    "Voice · Kokoro": "Ses · Kokoro", "Voice · Piper (offline)": "Ses · Piper (çevrimdışı)", "Voice · Edge (online)": "Ses · Edge (çevrimiçi)",
    "Voice · OpenAI-compatible API": "Ses · OpenAI uyumlu API",
    "supported": "destekliyor", "not supported": "desteklemiyor", "Use": "Kullan", "Download": "İndir", "downloaded": "indirildi",
    "{n} voices": "{n} ses", "no voices for this language": "bu dil için ses yok", "Could not load the list (offline?)": "Liste yüklenemedi (internet yok mu?)",
    "multilingual models (not .en)": "çok dilli modeller (.en olmayan)", "current model {m} is English-only": "seçili model {m} sadece İngilizce",
    "Whisper API: yes": "Whisper API: evet", "most multilingual models": "çoğu çok dilli model",
    "Picked. Press Save to keep it.": "Seçildi. Kalıcı olması için Kaydet'e bas.",
  },
};

let UI_LANG = (() => { try { return localStorage.getItem("ep.ui_lang") || "en"; } catch (_) { return "en"; } })();
if (!I18N[UI_LANG]) UI_LANG = "en";

/** Translate an English key, filling {placeholders}. */
function t(key, vars) {
  let s = (I18N[UI_LANG] && I18N[UI_LANG][key]) || key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
  return s;
}

/* Reverse lookup so text already shown in one language can switch to another. */
const I18N_REV = {};
for (const tbl of Object.values(I18N)) for (const [k, v] of Object.entries(tbl)) I18N_REV[v] = k;
const keyOf = (s) => (s in I18N_REV ? I18N_REV[s] : s);

function applyI18n(root = document.body) {
  document.documentElement.lang = UI_LANG;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (n.parentElement.closest("script,style,.msg,#modalBody") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
  });
  for (let n; (n = walker.nextNode());) {
    const raw = n.nodeValue, trimmed = raw.trim();
    if (!trimmed) continue;
    const out = t(keyOf(trimmed));
    if (out !== trimmed) n.nodeValue = raw.replace(trimmed, out);
  }
  for (const attr of ["placeholder", "title", "aria-label"]) {
    root.querySelectorAll(`[${attr}]`).forEach((el) => {
      const v = el.getAttribute(attr);
      const out = t(keyOf(v));
      if (out !== v) el.setAttribute(attr, out);
    });
  }
}

function setUiLang(lang) {
  UI_LANG = I18N[lang] ? lang : "en";
  try { localStorage.setItem("ep.ui_lang", UI_LANG); } catch (_) {}
  applyI18n();
}
