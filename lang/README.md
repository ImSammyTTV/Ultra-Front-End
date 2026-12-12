# Translating Ultra Front End

Each file here is one language: `es.json` (Spanish), `pt-BR.json` (Brazilian Portuguese), `fr.json` (French) and
`de.json` (German). Each holds every English text the app shows, as `"English": "translation"`. An empty translation
shows the English, so a file can be filled in a bit at a time.

- Change only the text on the right. Never change, add or remove a key on the left: the app finds texts by their
  English, letter for letter.
- Keep every `{placeholder}` exactly as it is (`{name}`, `{n}`, `{button}` and so on). They are filled in when the
  text is shown, and can move anywhere in your sentence.
- Keep HTML tags (`<b>`, `</b>`) and entities (`&amp;`) exactly, around the same words. `{button}`, and in hints
  `{a}`, `{b}`, `{x}`, `{y}`, `{lb}`, `{rb}`, become a controller button's picture.
- Keep it short. Most texts sit on one line of a TV screen; a translation much longer than the English may be cut off.
- Speak to the person informally (Spanish `tú`, Portuguese `você`, French `tu`, German `du`), the same way all through
  the file.
- Don't translate product names, game titles or store names: Ultra Front End, Steam, Epic Games, GOG, Xbox,
  PlayStation, RetroArch, SteamGridDB, IsThereAnyDeal and the like stay as they are.
- "Quick Access" is the name of the side panel. Leave it in English unless you choose one term for it and use that
  everywhere.
- One and many: a text such as `{n} game` comes with its own `{n} games`. Fill in both; the app picks the right one for
  the number with your language's own rule (French uses the singular for 0).
- Write the file as UTF-8, and keep it valid JSON (straight double quotes around each text; a `"` inside a text is
  written `\"`).

Check your work from the project folder with `python tools/lang_check.py`. It says how many texts each language has
translated, and fails if a translation lost a placeholder or a tag. When the code gains or drops texts,
`python tools/lang_check.py --write` adds the new ones (empty) and removes the old ones, keeping the order.

To see the app in a language, choose it in Settings › General › Language. To see which texts aren't translatable yet,
open the app with `?lang=xx` at the end of its address: every translatable text then shows accented and in brackets.
