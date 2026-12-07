const SHARED_HELPERS_SCRIPT_RE =
  /<script>\s*(function applySharedCardViewBehavior\([\s\S]*?\n\})\s*<\/script>/m;
const CARD_DECK_SCRIPT_RE = /<script>\s*(function cardDeck\(\)\s*\{[\s\S]*?\n\})\s*<\/script>/m;

function substitutePlaceholders(scriptSource, replacements) {
  const lookup = new Map(
    Object.entries({
      '{{ current_user.card_style|default("sans") }}': replacements.cardStyle ?? "sans",
      "{{ csrf_token }}": replacements.csrfToken ?? "",
      '{{ url_for("practice.start_practice_session") }}':
        replacements.practiceStartUrl ?? "/practice/start",
    }),
  );

  let output = scriptSource;
  for (const [needle, replacement] of lookup.entries()) {
    output = output.split(needle).join(replacement);
  }

  const unresolved = output.match(/\{\{[^}]+\}\}/g);
  if (unresolved) {
    throw new Error(`Unresolved Jinja placeholder(s): ${unresolved.join(", ")}`);
  }

  return output;
}

export async function loadCardDeckFactory(replacements = {}) {
  const template = await Deno.readTextFile("templates/cards.html");
  const helperMatch = template.match(SHARED_HELPERS_SCRIPT_RE);
  const match = template.match(CARD_DECK_SCRIPT_RE);
  if (!helperMatch || !match) {
    throw new Error("Could not find cardDeck() script in templates/cards.html");
  }

  const helperSource = substitutePlaceholders(helperMatch[1], replacements);
  const scriptSource = substitutePlaceholders(match[1], replacements);
  return new Function(`${helperSource}\n${scriptSource}\nreturn cardDeck;`)();
}
