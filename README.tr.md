# video2md

Video/ses dosyalarını MCP sunucusu aracılığıyla transkript ve rapora (Markdown veya LaTeX) dönüştürür.

## Hızlı başlangıç

```bash
uvx --from git+https://github.com/farukerdem34/video2md video2md
```

MCP istemci yapılandırmanıza ekleyin (`~/.claude.json`, `.mcp.json` veya `opencode.jsonc`):

```json
{
  "mcpServers": {
    "video2md": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/farukerdem34/video2md", "video2md"]
    }
  }
}
```

Ardından ajanınıza sorun: *" /path/to/video.mp4 dosyasından Markdown rapor yaz"* — ajan `get_media_info` ve `transcribe` çağırır, ardından raporu yazar.

## Claude Code eklentisi

```bash
claude --plugin-dir /path/to/video2md
# veya
claude plugin marketplace add farukerdem34/video2md
claude plugin install video2md@video2md-marketplace
```
Komutlar: `/video2md:latex input.mp4`, `/video2md:markdown input.webm`.

## OpenCode

Eklentiyi CLI ile kurun:

```bash
opencode plugin add farukerdem34/video2md
```

Bu komut `video2md` MCP sunucusunu ve skills, commands, agents'ı kaydeder. Ya da depoyu OpenCode'da açın; `.opencode/` paketi otomatik yüklenir.

## Canlı transkripsiyon (macOS)

`video2md live`, sistem sesini (Zoom/Meet/Teams görüşmesi) yakalar ve toplantı sürerken
`transcript.md` dosyasına zaman damgalı transkript ekler. Bu bir CLI modudur, MCP aracı değildir.

Gereksinimler: macOS 13+, Xcode Command Line Tools (`xcode-select --install`) ve terminal/ajan
uygulamanız için Ekran Kaydı izni.

```bash
uv run video2md live --out transcript.md --language tr --model small
```

İlk çalıştırma küçük bir ScreenCaptureKit yardımcısını derler (~10–30 sn) ve modeli indirebilir
(~500 MB). Durdurmak için Ctrl-C; transkript bir oturum kapanış satırıyla biter.

Yakalamayı tek bir uygulama veya pencereyle sınırlamak için seçici ekleyin:

```bash
uv run video2md live --app Zoom --out transcript.md
uv run video2md live --app "Brave Browser" --app Slack --out transcript.md
uv run video2md live --window-title "Standup" --out transcript.md
```

`--app` tekrarlanabilir; uygulama adı, paket kimliği veya büyük/küçük harf duyarsız alt dize ile
eşleşir. `--window-title` ekrandaki tek bir pencereyi alt dizeyle eşler. İkisi birbirini dışlar;
hiçbiri verilmezse tüm sistem sesi yakalanır. Eşleşme yoksa veya pencere belirsizse adaylar
listelenir ve 1 ile çıkılır. Filtreli yakalama uygulama düzeyinde sestir; pencere başına izolasyon
garantisi değildir.

İsteğe bağlı notlar: kaydediciyi arka planda çalıştırın, sonra ajanınızdan "notları `notes.md`
dosyasına Obsidian callout'ları ile güncelle" isteyin. `live-notes` skill'i yalnızca yeni transkript
satırlarını okur ve mevcut notları ezmeden dosyaya ekler. Claude Code'da
`/video2md:live [transcript.md] [notes.md]` bir oturum başlatır.

## Katkıda bulunma

Sorun bildirimleri ve PR'ler için [github.com/farukerdem34/video2md](https://github.com/farukerdem34/video2md).

```bash
git clone https://github.com/farukerdem34/video2md.git
cd video2md
uv sync --all-extras
uv run pytest
```

## Belgeler

- İngilizce detaylı rehber: [docs/guide.md](docs/guide.md)
- Türkçe detaylı rehber: [docs/guide.tr.md](docs/guide.tr.md)
- İngilizce hızlı başlangıç: [README.md](README.md)
