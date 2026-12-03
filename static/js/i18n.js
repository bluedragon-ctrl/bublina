// Texts shown on the page, in Czech and English.
export const UI = {
  cs: { lang: "cs", talk: "Mluv", listening: "Poslouchám…", thinking: "Přemýšlím…", speaking: "Mluvím…", playing: "Hraju…",
        oops: "Jejda, zamotaly se mi uši. Zkus to prosím znovu!", mic: "Potřebuju mikrofon. Požádej dospělého o pomoc.",
        newConv: "Znovu", newConvTitle: "Nový rozhovor", placeholder: "Napiš otázku…", send: "Pošli",
        replay: "Přehrát znovu (R)", readAloud: "Přečíst nahlas (R)",
        hint: "Drž tlačítko nebo <kbd>mezerník</kbd> · <kbd>R</kbd> zopakuje odpověď",
        // Bublina's first line in the chat, by time of day (never sent to Claude).
        greeting: { dawn: "Dobré ráno! Na co se chceš zeptat?", day: "Ahoj! Na co se chceš zeptat?",
                    dusk: "Dobrý večer! Na co se chceš zeptat?", night: "Dobrý večer! Na co se chceš zeptat?" },
        tool: { used: "použila nástroj", calculate: "Kalkulačka", random: "Náhoda", days: "Kalendář",
                convert: "Převod jednotek", get_weather: "Počasí", lookup_encyclopedia: "Encyklopedie", draw_picture: "Kreslení", play_music: "Hudba", play: "Přehrát písničku", play_sound: "Zvuky", word_game: "Hádání slov", playSound: "Přehrát zvuk", reveal: "Ukázat, co to bylo", other: "Nástroj", failed: "Tohle nástroj nezvládl.",
                randomMain: (a, b, r) => `Náhodné číslo od ${a} do ${b}: ${r}`,
                daysMain: (d, m, r) => `Do ${d}. ${m}. zbývá dní: ${r}`,
                whyTitle: "Co je nástroj?",
                why: "Nástroj je malý program, který Bublině pomáhá. Kalkulačka spočítá příklad vždycky " +
                     "přesně, počasí zjistí, jak je venku, encyklopedie najde, co se o věci ví, kreslení nakreslí obrázek, hudba zahraje písničku na klavír, zvuky přehrají, jak dělá třeba kravička, a hádání slov otevře okénko s hrou a hlídá tajné slovo. Bez nástroje by Bublina jen odhadovala. " +
                     "Velké chatboty to dělají úplně stejně!" },
        // Games in a window (game.js), and each game's own texts.
        game: { stop: "Konec hry", done: "Hotovo", result: { won: "Hurá, máš to! 🎉", lost: "Tentokrát to nevyšlo…" } },
        wordGame: { won: "Uhodnuto! 🎉", hint: (h) => `Nápověda: ${h}`, wrong: "Vedle", bubbles: (n, m) => `Zbývá bublinek: ${n} z ${m}` } },
  en: { lang: "en", talk: "Talk", listening: "Listening…", thinking: "Thinking…", speaking: "Speaking…", playing: "Playing…",
        oops: "Oops, my ears got tangled, try again!", mic: "I need the microphone. Ask a grown-up for help.",
        newConv: "Again", newConvTitle: "New conversation", placeholder: "Type a question…", send: "Send",
        replay: "Play again (R)", readAloud: "Read aloud (R)",
        hint: "Hold the button or <kbd>space</kbd> · <kbd>R</kbd> repeats the answer",
        greeting: { dawn: "Good morning! What do you want to ask?", day: "Hi! What do you want to ask?",
                    dusk: "Good evening! What do you want to ask?", night: "Good evening! What do you want to ask?" },
        tool: { used: "used a tool", calculate: "Calculator", random: "Random number", days: "Calendar",
                convert: "Unit converter", get_weather: "Weather", lookup_encyclopedia: "Encyclopedia", draw_picture: "Drawing", play_music: "Music", play: "Play the tune", play_sound: "Sounds", word_game: "Word game", playSound: "Play the sound", reveal: "Show what it was", other: "Tool", failed: "The tool couldn't do this one.",
                randomMain: (a, b, r) => `Random number from ${a} to ${b}: ${r}`,
                daysMain: (d, m, r) => `Days until ${d}/${m}: ${r}`,
                whyTitle: "What is a tool?",
                why: "A tool is a small program that helps Bublina. The calculator always gets sums exactly " +
                     "right, the weather tool checks what it's like outside, the encyclopedia looks things up, the drawing tool draws pictures, the music tool plays tunes on the piano, the sound tool plays sounds like a cow mooing, and the word game opens a game window and keeps the secret word. Without tools Bublina could " +
                     "only guess. Big chatbots work the same way!" },
        game: { stop: "Stop the game", done: "Done", result: { won: "Hooray, you did it! 🎉", lost: "Not this time…" } },
        wordGame: { won: "You got it! 🎉", hint: (h) => `Hint: ${h}`, wrong: "Not in it", bubbles: (n, m) => `Bubbles left: ${n} of ${m}` } },
};
