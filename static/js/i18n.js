// Texts shown on the page, in Czech and English.
export const UI = {
  cs: { talk: "Mluv", listening: "Poslouchám…", thinking: "Přemýšlím…", speaking: "Mluvím…",
        oops: "Jejda, zamotaly se mi uši. Zkus to prosím znovu!", mic: "Potřebuju mikrofon. Požádej dospělého o pomoc.",
        newConv: "Znovu", newConvTitle: "Nový rozhovor", placeholder: "Napiš otázku…", send: "Pošli",
        replay: "Přehrát znovu", hint: "Drž tlačítko nebo <kbd>mezerník</kbd>",
        status: { idle: "Ahoj! Na co se chceš zeptat?", listening: "Poslouchám tě…",
                  thinking: "Hmm, přemýšlím…", speaking: "Povídám…" },
        tool: { used: "použila nástroj", calculate: "Kalkulačka", random: "Náhoda", days: "Kalendář",
                get_weather: "Počasí", other: "Nástroj", failed: "Tohle nástroj nezvládl.",
                randomMain: (a, b, r) => `Náhodné číslo od ${a} do ${b}: ${r}`,
                daysMain: (d, m, r) => `Do ${d}. ${m}. zbývá dní: ${r}`,
                whyTitle: "Co je nástroj?",
                why: "Nástroj je malý program, který Bublině pomáhá. Kalkulačka spočítá příklad vždycky " +
                     "přesně a počasí zjistí, jak je venku. Bez nástroje by Bublina jen odhadovala. " +
                     "Velké chatboty to dělají úplně stejně!" } },
  en: { talk: "Talk", listening: "Listening…", thinking: "Thinking…", speaking: "Speaking…",
        oops: "Oops, my ears got tangled, try again!", mic: "I need the microphone. Ask a grown-up for help.",
        newConv: "Again", newConvTitle: "New conversation", placeholder: "Type a question…", send: "Send",
        replay: "Play again", hint: "Hold the button or <kbd>space</kbd>",
        status: { idle: "Hi! What do you want to ask?", listening: "I'm listening…",
                  thinking: "Hmm, let me think…", speaking: "Talking…" },
        tool: { used: "used a tool", calculate: "Calculator", random: "Random number", days: "Calendar",
                get_weather: "Weather", other: "Tool", failed: "The tool couldn't do this one.",
                randomMain: (a, b, r) => `Random number from ${a} to ${b}: ${r}`,
                daysMain: (d, m, r) => `Days until ${d}/${m}: ${r}`,
                whyTitle: "What is a tool?",
                why: "A tool is a small program that helps Bublina. The calculator always gets sums exactly " +
                     "right, and the weather tool checks what it's like outside. Without tools Bublina could " +
                     "only guess. Big chatbots work the same way!" } },
};
