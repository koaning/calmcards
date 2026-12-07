import {
  assert,
  assertEquals,
  assertExists,
  assertStringIncludes,
} from "@std/assert";

import { ensureCardDeckTestEnv, resetDom } from "./card-deck-test-env.js";
import { fetchAsUser, loginOnce } from "./login.js";
import { loadCardDeckFactory } from "./load-card-deck.js";

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function makeRefs() {
  const searchInput = document.createElement("input");
  const newFrontInput = document.createElement("input");
  const editFrontInput = document.createElement("input");
  document.body.replaceChildren(searchInput, newFrontInput, editFrontInput);
  return {
    searchInput,
    newFrontInput,
    editFrontInput,
    cardFront: document.createElement("div"),
    cardBack: document.createElement("div"),
    newFrontPreview: document.createElement("div"),
    newBackPreview: document.createElement("div"),
    newTagsDraftInput: document.createElement("input"),
  };
}

async function createDeck() {
  ensureCardDeckTestEnv();
  resetDom();
  const cardDeck = await loadCardDeckFactory({ csrfToken: "test-csrf" });
  const deck = cardDeck();
  deck.$refs = makeRefs();
  deck.$nextTick = (callback) => callback();
  window.renderCardContent = () => {};
  globalThis.fetch = () => {
    throw new Error("Unexpected fetch in pure component test");
  };
  window.fetch = globalThis.fetch;
  return deck;
}

async function createDeckWithServer() {
  ensureCardDeckTestEnv();
  resetDom();
  const { csrfToken } = await loginOnce();
  const cardDeck = await loadCardDeckFactory({ csrfToken });
  const deck = cardDeck();
  deck.$refs = makeRefs();
  deck.$nextTick = (callback) => callback();
  window.renderCardContent = () => {};
  globalThis.fetch = fetchAsUser;
  window.fetch = fetchAsUser;
  return deck;
}

async function fetchCardsBySearch(search) {
  const response = await fetchAsUser(`/api/cards?search=${encodeURIComponent(search)}`);
  assertEquals(response.status, 200);
  return response.json();
}

async function fetchJsonAsUser(path, init) {
  const response = await fetchAsUser(path, init);
  assertEquals(response.status, 200);
  return response.json();
}

async function createPersistedCard() {
  const deck = await createDeckWithServer();
  await deck.init();

  const suffix = crypto.randomUUID().slice(0, 8);
  const front = `JS test front ${suffix}`;
  const back = `JS test back ${suffix}`;

  deck.startCreate();
  deck.newFront = front;
  deck.newBack = back;
  deck.newTags = "js-real, science";
  await deck.saveNewCard(false);
  await wait(450);

  const createdCards = await fetchCardsBySearch(front);
  assertEquals(createdCards.cards.length, 1);

  return {
    back,
    deck,
    front,
    persistedCard: createdCards.cards[0],
    suffix,
  };
}

Deno.test("cardDeck tag draft helpers normalize and dedupe chips", async () => {
  const deck = await createDeck();

  deck.editTags = "alpha";
  deck.editTagsDraft = "beta, alpha, gamma";
  deck.commitEditTagDraft();
  assertEquals(deck.editTags, "alpha, beta, gamma");
  deck.removeEditTag(1);
  assertEquals(deck.editTags, "alpha, gamma");
  deck.editTagsDraft = "";
  deck.editTagBackspace();
  assertEquals(deck.editTags, "alpha");

  deck.newTags = "science";
  deck.newTagsDraft = "math, science, biology";
  deck.commitNewTagDraft();
  assertEquals(deck.newTags, "science, math, biology");
  deck.removeNewTag(1);
  assertEquals(deck.newTags, "science, biology");
  deck.newTagsDraft = "";
  deck.newTagBackspace();
  assertEquals(deck.newTags, "science");
});

Deno.test("cardDeck create preview preference persists and gates rendering", async () => {
  const deck = await createDeck();
  window.localStorage.removeItem("cardCreatePreviewEnabled");

  deck.initCreatePreviewPreference();
  assertEquals(deck.createPreviewEnabled, true);

  const rendered = [];
  window.renderCardContent = (_el, raw) => {
    rendered.push(raw);
  };

  deck.newFront = "Front preview";
  deck.renderCreatePreview("front");
  assertEquals(rendered, ["Front preview"]);

  deck.toggleCreatePreview();
  assertEquals(deck.createPreviewEnabled, false);
  assertEquals(window.localStorage.getItem("cardCreatePreviewEnabled"), "false");

  deck.newFront = "Hidden preview";
  deck.renderCreatePreview("front");
  assertEquals(rendered, ["Front preview"]);

  deck.newBack = "Back preview";
  deck.toggleCreatePreview();
  assertEquals(deck.createPreviewEnabled, true);
  assertEquals(window.localStorage.getItem("cardCreatePreviewEnabled"), "true");
  assertEquals(rendered, ["Front preview", "Hidden preview", "Back preview"]);
});

Deno.test("cardDeck tag autocomplete uses the current token and triggers a refresh", async () => {
  const deck = await createDeck();

  deck.allTags = ["biology", "history", "math", "science", "scifi"];
  deck.searchQuery = "topic #sc";
  deck.$refs.searchInput.value = deck.searchQuery;
  deck.$refs.searchInput.setSelectionRange(deck.searchQuery.length, deck.searchQuery.length);
  deck.updateTagDropdown();
  assertEquals(deck.showTagDropdown, true);
  assertEquals(deck.tagPartial, "sc");
  assertEquals(deck.filteredTags, ["science", "scifi"]);

  let completeTagFetches = 0;
  deck.fetchCards = () => {
    completeTagFetches += 1;
  };
  deck.completeTag("science");
  assertEquals(deck.searchQuery, "topic #science ");
  assertEquals(deck.showTagDropdown, false);
  assertEquals(completeTagFetches, 1);
});

Deno.test("cardDeck keyboard shortcuts dispatch to the expected actions", async () => {
  const deck = await createDeck();

  assertEquals(deck.fontClass, "");
  deck.cardStyle = "serif";
  assertEquals(deck.fontClass, "font-serif");
  assertEquals(deck.currentCard.front, "");

  let nextCalls = 0;
  let prevCalls = 0;
  let flipCalls = 0;
  let editCalls = 0;
  let flagCalls = 0;
  let createCalls = 0;
  let practiceCalls = 0;
  let focused = false;
  deck.cards = [{ id: 1, front: "one", back: "two", front_raw: "one", back_raw: "two", tags: [] }];
  deck.next = () => { nextCalls += 1; };
  deck.prev = () => { prevCalls += 1; };
  deck.flip = () => { flipCalls += 1; };
  deck.startEdit = () => { editCalls += 1; };
  deck.toggleFlag = () => { flagCalls += 1; };
  deck.startCreate = () => { createCalls += 1; };
  deck.startPractice = () => { practiceCalls += 1; };
  deck.$refs.searchInput.focus = () => {
    focused = true;
  };

  for (const key of ["ArrowRight", "ArrowLeft", " ", "e", "f", "/", "n", "p"]) {
    deck.handleKey({
      key,
      target: { tagName: "DIV" },
      preventDefault() {},
      metaKey: false,
      ctrlKey: false,
    });
  }

  assertEquals(nextCalls, 1);
  assertEquals(prevCalls, 1);
  assertEquals(flipCalls, 1);
  assertEquals(editCalls, 1);
  assertEquals(flagCalls, 1);
  assertEquals(createCalls, 1);
  assertEquals(practiceCalls, 1);
  assertEquals(focused, true);
});

Deno.test("cardDeck init hydrates local state from the live API responses", async () => {
  const expectedCards = await fetchJsonAsUser("/api/cards");
  const expectedTags = await fetchJsonAsUser("/api/tags");
  const deck = await createDeckWithServer();

  await deck.init();

  assertEquals(deck.cards, expectedCards.cards);
  assertEquals(deck.totalCards, expectedCards.total);
  assertEquals(deck.dueCount, expectedCards.due_count);
  assertEquals(deck.hasMore, expectedCards.has_more);
  assertEquals(deck.allTags, expectedTags.tags);
});

Deno.test("cardDeck fetchCards applies the current search query", async () => {
  const expectedCards = await fetchJsonAsUser("/api/cards?search=%23biology");
  const deck = await createDeckWithServer();

  deck.searchQuery = "#biology";
  await deck.fetchCards();

  assertEquals(deck.cards, expectedCards.cards);
  assertEquals(deck.totalCards, expectedCards.total);
  assertEquals(deck.dueCount, expectedCards.due_count);
});

Deno.test("cardDeck saveNewCard prepends the created card and persists it", async () => {
  const { deck, front } = await createPersistedCard();

  assertEquals(deck.cards[0].front_raw, front);
  assertEquals(deck.creating, false);

  const createdCards = await fetchCardsBySearch(front);
  assertEquals(createdCards.cards.length, 1);
  assertEquals([...deck.cards[0].tags].sort(), ["js-real", "science"]);
  assertEquals([...createdCards.cards[0].tags].sort(), ["js-real", "science"]);
});

Deno.test("cardDeck saveEdit updates the current card and persists the edit", async () => {
  const { deck, persistedCard, suffix } = await createPersistedCard();

  deck.currentIndex = 0;
  deck.startEdit();
  deck.editFront = `Edited front ${suffix}`;
  deck.editBack = `Edited back ${suffix}`;
  deck.editTags = "edited-tag, science";
  await deck.saveEdit();
  assertEquals(deck.currentCard.front_raw, `Edited front ${suffix}`);
  assertEquals([...deck.currentCard.tags].sort(), ["edited-tag", "science"]);
  await wait(650);
  assertEquals(deck.editing, false);

  const editedCards = await fetchCardsBySearch(`Edited front ${suffix}`);
  assertEquals(editedCards.cards.length, 1);
  assertEquals(editedCards.cards[0].id, persistedCard.id);
  assertEquals([...editedCards.cards[0].tags].sort(), ["edited-tag", "science"]);
});

Deno.test("cardDeck toggleFlag syncs the local card with the persisted flagged state", async () => {
  const { deck, front } = await createPersistedCard();

  const initialFlag = deck.currentCard.flagged;
  await deck.toggleFlag();
  assertEquals(deck.currentCard.flagged, !initialFlag);
  const flaggedCards = await fetchCardsBySearch(front);
  assertEquals(flaggedCards.cards[0].flagged, !initialFlag);
});

Deno.test("cardDeck deleteCard removes the current card locally and on the server", async () => {
  const { deck, persistedCard } = await createPersistedCard();

  globalThis.confirm = () => true;
  await deck.deleteCard();
  assert(deck.cards.every((card) => card.id !== persistedCard.id));
  const deletedCards = await fetchCardsBySearch(persistedCard.front_raw);
  assertEquals(deletedCards.cards.length, 0);
});

Deno.test("cardDeck new-card tag autocomplete filters by draft and excludes existing chips", async () => {
  const deck = await createDeck();
  deck.allTags = ["biology", "history", "math", "science", "scifi"];
  deck.newTags = "scifi";
  deck.newTagsDraft = "sc";
  deck.newTagDropdownOpen = true;

  assertEquals(deck.newTagFiltered, ["science"]);

  deck.newTagDropdownOpen = false;
  assertEquals(deck.newTagFiltered, []);

  deck.newTagDropdownOpen = true;
  deck.newTagsDraft = "";
  assertEquals(deck.newTagFiltered, []);
});

Deno.test("cardDeck addNewTagSuggestion appends, dedupes, clears draft, and closes dropdown", async () => {
  const deck = await createDeck();
  deck.allTags = ["math", "science"];
  deck.newTags = "math";
  deck.newTagsDraft = "sc";
  deck.newTagDropdownOpen = true;
  deck.newTagActiveIndex = 0;

  deck.addNewTagSuggestion("science");
  assertEquals(deck.newTags, "math, science");
  assertEquals(deck.newTagsDraft, "");
  assertEquals(deck.newTagDropdownOpen, false);
  assertEquals(deck.newTagActiveIndex, -1);

  deck.newTagsDraft = "ma";
  deck.newTagDropdownOpen = true;
  deck.addNewTagSuggestion("math");
  assertEquals(deck.newTags, "math, science");
});

Deno.test("cardDeck edit-card tag autocomplete filters by draft and excludes existing chips", async () => {
  const deck = await createDeck();
  deck.allTags = ["biology", "history", "math", "science", "scifi"];
  deck.editTags = "biology";
  deck.editTagsDraft = "b";
  deck.editTagDropdownOpen = true;

  assertEquals(deck.editTagFiltered, []);

  deck.editTagsDraft = "h";
  assertEquals(deck.editTagFiltered, ["history"]);

  deck.addEditTagSuggestion("history");
  assertEquals(deck.editTags, "biology, history");
  assertEquals(deck.editTagsDraft, "");
  assertEquals(deck.editTagDropdownOpen, false);
});

Deno.test("cardDeck onChipTagKeydown navigates with arrows, accepts on enter, commits on comma", async () => {
  const deck = await createDeck();
  deck.allTags = ["math", "science", "scifi"];
  deck.newTagsDraft = "s";
  deck.newTagDropdownOpen = true;
  deck.newTagActiveIndex = -1;

  function key(k) {
    let prevented = false;
    let stopped = false;
    deck.onChipTagKeydown({
      key: k,
      preventDefault() { prevented = true; },
      stopPropagation() { stopped = true; },
    }, "new");
    return { prevented, stopped };
  }

  assertEquals(deck.newTagFiltered, ["science", "scifi"]);

  let r = key("ArrowDown");
  assertEquals(deck.newTagActiveIndex, 0);
  assertEquals(r.prevented, true);

  r = key("ArrowDown");
  assertEquals(deck.newTagActiveIndex, 1);

  r = key("ArrowUp");
  assertEquals(deck.newTagActiveIndex, 0);

  r = key("Enter");
  assertEquals(deck.newTags, "science");
  assertEquals(deck.newTagsDraft, "");
  assertEquals(deck.newTagDropdownOpen, false);
  assertEquals(r.prevented, true);

  deck.newTagsDraft = "fresh-tag";
  deck.newTagDropdownOpen = false;
  r = key(",");
  assertEquals(deck.newTags, "science, fresh-tag");
  assertEquals(deck.newTagsDraft, "");
  assertEquals(r.prevented, true);

  deck.newTagsDraft = "x";
  deck.newTagDropdownOpen = true;
  deck.newTagActiveIndex = -1;
  r = key("Enter");
  assertEquals(r.prevented, true);
  assertEquals(deck.newTagDropdownOpen, false);
});

Deno.test("cardDeck onChipTagKeydown escape closes dropdown without canceling create", async () => {
  const deck = await createDeck();
  deck.allTags = ["alpha", "beta"];
  deck.newTagsDraft = "a";
  deck.newTagDropdownOpen = true;
  deck.newTagActiveIndex = 0;

  let prevented = false;
  let stopped = false;
  deck.onChipTagKeydown({
    key: "Escape",
    preventDefault() { prevented = true; },
    stopPropagation() { stopped = true; },
  }, "new");

  assertEquals(deck.newTagDropdownOpen, false);
  assertEquals(deck.newTagActiveIndex, -1);
  assertEquals(prevented, true);
  assertEquals(stopped, true);
});

Deno.test("cardDeck startPractice scopes tag filters into the URL", async () => {
  const deck = await createDeck();
  deck.searchQuery = "hello #math #science";

  const originalLocation = window.location;
  let redirectedTo = null;
  Object.defineProperty(window, "location", {
    configurable: true,
    value: {
      origin: originalLocation.origin,
      get href() {
        return redirectedTo;
      },
      set href(value) {
        redirectedTo = value;
      },
    },
  });

  deck.startPractice();

  assertExists(redirectedTo);
  assertStringIncludes(redirectedTo, "/practice/start");
  assertStringIncludes(redirectedTo, "tags=math%2Cscience");

  Object.defineProperty(window, "location", {
    configurable: true,
    value: originalLocation,
  });
});
