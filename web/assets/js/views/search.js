// Busca global: clientes, contratos, recibos, documentos e importações.
import { get, qs } from "../api.js";
import { h, clear, money, fmtDate, pageHead, card, empty, badge } from "../ui.js";

export const entities = ["client", "contract", "payment"];

export async function render({ el, query }) {
  const q = (query.get("q") || "").trim();
  if (q.length < 2) { clear(el, pageHead("Busca"), empty("Digite pelo menos 2 letras na busca acima.", "search")); return; }
  const r = await get("/api/search" + qs({ q }));
  const total = r.clients.length + r.contracts.length + r.payments.length + r.documents.length + r.imports.length;
  const list = (items, row) => h("div", { class: "list" }, items.map(row));
  const sections = [
    r.clients.length && card(`Clientes (${r.clients.length})`, list(r.clients, (c) => h("a", { class: "row", href: `#/clientes/${c.id}` }, h("div", { class: "grow" }, c.name), h("small", null, c.phone || ""), c.archived ? h("span", { class: "badge" }, "Arquivado") : null))),
    r.contracts.length && card(`Contratos (${r.contracts.length})`, list(r.contracts, (k) => h("a", { class: "row", href: `#/contratos/${k.id}` }, h("div", { class: "grow" }, `Nº ${k.number} · ${k.client_name}`), badge("contract", k.status)))),
    r.payments.length && card(`Recibos (${r.payments.length})`, list(r.payments, (p) => h("a", { class: "row", href: `#/contratos/${p.contract_id}` }, h("div", { class: "grow" }, `Recibo nº ${p.receipt_number} · ${p.client_name}`), h("small", null, fmtDate(p.paid_on)), money(p.amount), p.reversed ? h("span", { class: "badge bad" }, "Estornado") : null))),
    r.documents.length && card(`Documentos (${r.documents.length})`, list(r.documents, (d) => h("a", { class: "row", href: d.client_id ? `#/clientes/${d.client_id}` : "#/" }, h("div", { class: "grow" }, d.filename || d.name), h("small", null, d.client_name || "")))),
    r.imports.length && card(`Importações (${r.imports.length})`, list(r.imports, (b) => h("a", { class: "row", href: `#/importacoes/${b.id}` }, h("div", { class: "grow" }, b.label), badge("batch", b.status)))),
  ].filter(Boolean);
  clear(el, pageHead(`Busca: “${q}”`, `${total} resultado(s)`), total ? h("div", { class: "grid" }, sections) : empty("Nada encontrado.", "search"));
}
