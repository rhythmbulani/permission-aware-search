"use strict";

const ROLE_NAMES = {
  intern: "Intern",
  engineer: "Engineer",
  "hr-manager": "HR manager",
  "finance-legal": "Finance and legal",
};
const AREAS = [
  ["everyone", "General pages"],
  ["engineering", "Security"],
  ["people", "Pay and hiring"],
  ["finance-legal", "Finance and legal"],
];
// Each example picks two roles whose allowed pages differ on it.
const EXAMPLES = [
  ["What should I do if my laptop is lost or stolen?", "intern", "hr-manager"],
  ["What happens in the week leading up to the earnings call?", "engineer", "finance-legal"],
  ["How do I enable full disk encryption on a Linux laptop?", "intern", "engineer"],
  ["What is a manager of one?", "intern", "hr-manager"],
];

const form = document.getElementById("form");
const input = document.getElementById("question");
const button = form.querySelector("button");
const tokens = {};
let columns = [];
let latest = 0;

function make(tag, text, className) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function post(path, body, token) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { method: "POST", headers, body: JSON.stringify(body) });
  if (!response.ok) throw Object.assign(new Error(), { status: response.status });
  return response.json();
}

async function ask(question, role) {
  for (let attempt = 0; ; attempt++) {
    tokens[role] ??= (await post("/session", { role })).token;
    try {
      return await post("/ask", { question }, tokens[role]);
    } catch (error) {
      if (error.status !== 401 || attempt) throw error;
      delete tokens[role]; // the session ended, so start a new one
    }
  }
}

function showAnswer(column, reply) {
  const parts = [];
  // Text is only ever added as text, never as HTML.
  const answer = make("p", "", reply.found ? "" : "quiet");
  for (const piece of reply.answer.split(/(\[\d+\])/)) {
    const number = piece.match(/^\[(\d+)\]$/)?.[1];
    const source = number && reply.sources[number - 1];
    if (source) {
      const link = make("a", piece, "cite");
      link.href = source.url;
      link.target = "_blank";
      link.rel = "noopener";
      link.title = source.title;
      answer.append(link);
    } else {
      answer.append(piece);
    }
  }
  parts.push(answer);
  if (reply.sources.length) {
    parts.push(make("h3", reply.found ? "Sources" : "Pages that may help"));
    const list = make("ol");
    for (const source of reply.sources) {
      const item = make("li");
      const link = make("a", source.title);
      link.href = source.url;
      link.target = "_blank";
      link.rel = "noopener";
      item.append(link, make("span", source.excerpt, "excerpt"));
      list.append(item);
    }
    parts.push(list);
  }
  column.reply.replaceChildren(...parts);
}

function showError(column, status) {
  const message =
    status === 429
      ? "Too many questions in a short time. Wait a minute, then ask again."
      : "Something went wrong. Check your connection, then ask again.";
  column.reply.replaceChildren(make("p", message));
}

async function askBoth() {
  const question = input.value.trim();
  if (!question) return;
  const turn = ++latest;
  button.disabled = true;
  if (matchMedia("(max-width: 720px)").matches) {
    document.getElementById("columns").scrollIntoView(); // otherwise the answers are off screen
  }
  await Promise.all(
    columns.map(async (column) => {
      column.reply.replaceChildren(make("p", "Searching the pages this role can see…", "quiet"));
      try {
        const reply = await ask(question, column.select.value);
        if (turn === latest) showAnswer(column, reply);
      } catch (error) {
        if (turn === latest) showError(column, error.status);
      }
    }),
  );
  if (turn === latest) button.disabled = false;
  showUsage();
}

const count = (value) =>
  value > 0 && value < 0.01
    ? "Under 0.01"
    : value.toLocaleString("en", { maximumFractionDigits: value < 10 ? 2 : 0 });

async function showUsage() {
  const box = document.getElementById("services");
  try {
    const response = await fetch("/usage");
    if (!response.ok) throw new Error();
    const { services } = await response.json();
    box.replaceChildren(
      ...services.map((service) => {
        const panel = make("div", "", "service");
        panel.append(make("h3", `${service.name}, ${service.period}`));
        for (const { label, used, limit, unit } of service.amounts) {
          const left = Math.max(0, limit - used);
          const share = (left / limit) * 100;
          // Never round up to "100% left" once something has been used.
          const percent = used > 0 && share > 99 ? "Over 99" : Math.floor(share);
          const row = make("p", "", "amount");
          row.append(make("span", label), make("strong", `${percent}% left`));
          const meter = make("meter");
          meter.max = limit;
          meter.low = limit * 0.2;
          meter.high = limit * 0.5;
          meter.optimum = limit;
          meter.value = left;
          meter.setAttribute("aria-label", `${label} left`);
          panel.append(row, meter);
          panel.append(make("p", `${count(used)} of ${count(limit)} ${unit} used`.replace("  ", " "), "used"));
        }
        panel.append(make("p", service.note, "note"));
        return panel;
      }),
    );
  } catch {
    box.replaceChildren(make("p", "Usage can't be read right now."));
  }
}

function showAccess(column, roles) {
  const groups = roles.find((role) => role.id === column.select.value).groups;
  column.access.replaceChildren(
    ...AREAS.map(([group, name]) =>
      groups.includes(group) ? make("li", name) : make("li", `${name}: hidden`, "hidden"),
    ),
  );
}

function clear(column) {
  column.reply.replaceChildren(make("p", "The answer for this role will appear here.", "quiet"));
}

async function start() {
  const roles = await (await fetch("/roles")).json();
  columns = ["intern", "hr-manager"].map((chosen) => {
    const section = document.getElementById("column").content.cloneNode(true).firstElementChild;
    const column = {
      select: section.querySelector("select"),
      access: section.querySelector(".access"),
      reply: section.querySelector(".reply"),
    };
    for (const { id } of roles) column.select.add(new Option(ROLE_NAMES[id] ?? id, id));
    column.select.value = chosen;
    column.select.addEventListener("change", () => {
      latest++; // an answer still on its way belongs to the old role
      button.disabled = false;
      showAccess(column, roles);
      columns.forEach(clear);
    });
    showAccess(column, roles);
    clear(column);
    document.getElementById("columns").append(section);
    return column;
  });
  for (const [question, ...pair] of EXAMPLES) {
    const example = make("button", question);
    example.type = "button";
    example.addEventListener("click", () => {
      input.value = question;
      columns.forEach((column, i) => {
        column.select.value = pair[i];
        showAccess(column, roles);
      });
      askBoth();
    });
    document.getElementById("examples").append(example);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  askBoth();
});
showUsage();
start().catch(() => {
  document.getElementById("columns").append(make("p", "The app didn't load. Refresh the page to try again."));
});
