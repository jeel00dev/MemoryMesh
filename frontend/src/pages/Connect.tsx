import { ArrowUpRight, Bot, Globe } from "lucide-react";
import { Tabs } from "radix-ui";
import type { ReactNode } from "react";
import { attr, value } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { CodeBlock } from "../ui/kit";

const TOOLS: [string, string][] = [
  ["catalog", "What this memory knows about"],
  ["remember", "Add facts or a message"],
  ["recall", "The answer, true at and known at any time"],
  ["why", "The evidence and decisions behind it"],
  ["history", "Every belief and correction"],
  ["which", "Which subjects have a value"],
  ["ask", "A question in plain words"],
];

const ENDPOINTS: [string, string, string][] = [
  ["POST", "/remember", "Add evidence"],
  ["GET", "/recall", "Read a fact"],
  ["GET", "/why", "Its evidence trail"],
  ["GET", "/history", "Every version of it"],
  ["GET", "/which", "Find subjects by value"],
  ["GET", "/ask?q=", "A question in plain words"],
  ["POST", "/settle", "What a person checked"],
  ["GET", "/events", "Live decisions (SSE)"],
];

function Step({ n, title, text, children }: { n: number; title: string; text: ReactNode; children: ReactNode }) {
  return (
    <div className="card step">
      <div className="step-side">
        <div className="row"><span className="step-num">{n}</span><h2>{title}</h2></div>
        <p className="muted">{text}</p>
      </div>
      <div className="step-main">{children}</div>
    </div>
  );
}

export function ConnectPage() {
  const { route, catalog } = useMesh();
  const memory = route.memory ?? "fleet";
  const origin = window.location.port === "5173" ? "http://localhost:8700" : window.location.origin;
  // The examples use a real fact of this memory: a settled value with a history, as its strongest source would report it.
  const top = [...(catalog?.sources ?? [])].sort((a, b) => b.authority - a.authority)[0];
  const picked = (catalog?.subjects ?? [])
    .flatMap((s) => s.facts.filter((f) => f.status === "accepted" && !f.derived && !f.member && ["string", "number"].includes(typeof f.value))
      .map((f) => ({ s, f })))
    .sort((a, b) => b.f.evidence - a.f.evidence)[0];
  const source = top?.id ?? "deploy";
  const entity = picked?.s.entity ?? "pay-api-01";
  const name = picked?.s.name ?? entity;
  const attribute = picked?.f.attribute ?? "runtime.default_python";
  const reported = JSON.stringify(picked ? picked.f.value : "3.13");
  const context = picked ? picked.f.context : { env: "prod" };
  const said = `${top?.name ?? "a deploy receipt"} says the ${attr(attribute).toLowerCase()} of ${name} is ${picked ? value(picked.f.value) : "3.13"}`;
  const contextQuery = Object.entries(context).map(([k, v]) => `${k}:${v}`).join(",");
  const contextJson = `{${Object.entries(context).map(([k, v]) => `"${k}": "${v}"`).join(", ")}}`;
  const question = `What is the ${attr(attribute).toLowerCase()} of ${name}?`;

  const claudeCode = `cd memorymesh/backend\nclaude mcp add memorymesh -- uv --directory "$(pwd)" run mm mcp --memory ${memory}`;
  const args = ["--directory", "/path/to/memorymesh/backend", "run", "mm", "mcp", "--memory", memory];
  const json = JSON.stringify({ mcpServers: { memorymesh: { command: "uv", args } } }, null, 2);
  const vscode = JSON.stringify({ servers: { memorymesh: { type: "stdio", command: "uv", args } } }, null, 2);
  const curl = `# remember: ${said}
curl ${origin}/v1/${memory}/remember \\
  -H 'content-type: application/json' -d '{
  "source": "${source}",
  "facts": [{"entity": "${entity}", "attribute": "${attribute}",
             "value": ${reported}, "context": ${contextJson}}]
}'

# recall: what is true now (swap recall for why to get the evidence trail)
curl -G ${origin}/v1/${memory}/recall \\
  -d entity=${encodeURIComponent(entity)} -d attribute=${attribute}${contextQuery ? ` \\
  --data-urlencode context=${JSON.stringify(contextQuery)}` : ""}

# or ask in plain words
curl -G ${origin}/v1/${memory}/ask --data-urlencode "q=${question}"`;
  const python = `import httpx

mesh = httpx.Client(base_url="${origin}/v1/${memory}")
mesh.post("/remember", json={"source": "${source}", "facts": [
    {"entity": "${entity}", "attribute": "${attribute}", "value": ${reported}, "context": ${contextJson}}]})

(answer,) = mesh.get("/recall", params={"entity": "${entity}", "attribute": "${attribute}",
                                       "context": "${contextQuery}"}).json()["answers"]
print(answer["value"], answer["status"], answer["since"])
print(mesh.get("/ask", params={"q": "${question}"}).json()["text"])`;
  const local = `# a model on this machine as the agent (llama.cpp, CPU only), using these tools over MCP
scripts/llm-server.sh &
cd backend
uv run python ../examples/local_agent.py --memory ${memory} \\
  "${question.replace("?", "")}, and why?"`;

  return (
    <div className="connect">
      <Step n={1} title="Run it" text={<>One process serves this UI, the API and the live event stream. Needs Python 3.12+ and PostgreSQL; set <code className="mono">MEMORYMESH_DSN</code> to use your own database.</>}>
        <CodeBlock code={"cd memorymesh/backend\nuv run mm serve"} />
      </Step>
      <Step n={2} title="Give your agent a memory" text="Any MCP client works. Your agent gets eight tools; no SDK, no prompt changes.">
        <Tabs.Root defaultValue="claude">
          <Tabs.List className="tabs compact" aria-label="Client">
            <Tabs.Trigger className="tab" value="claude">Claude Code</Tabs.Trigger>
            <Tabs.Trigger className="tab" value="json">Claude Desktop, Cursor</Tabs.Trigger>
            <Tabs.Trigger className="tab" value="vscode">VS Code</Tabs.Trigger>
            <Tabs.Trigger className="tab" value="local">A local model</Tabs.Trigger>
          </Tabs.List>
          <Tabs.Content value="claude"><CodeBlock code={claudeCode} /></Tabs.Content>
          <Tabs.Content value="json"><CodeBlock code={json} /></Tabs.Content>
          <Tabs.Content value="vscode"><CodeBlock code={`// .vscode/mcp.json\n${vscode}`} /></Tabs.Content>
          <Tabs.Content value="local"><CodeBlock code={local} /></Tabs.Content>
        </Tabs.Root>
      </Step>
      <Step n={3} title="Or call it over HTTP" text="Plain JSON from any language. Every error says what to do next.">
        <Tabs.Root defaultValue="curl">
          <Tabs.List className="tabs compact" aria-label="Language">
            <Tabs.Trigger className="tab" value="curl">curl</Tabs.Trigger>
            <Tabs.Trigger className="tab" value="python">Python</Tabs.Trigger>
          </Tabs.List>
          <Tabs.Content value="curl"><CodeBlock code={curl} /></Tabs.Content>
          <Tabs.Content value="python"><CodeBlock code={python} /></Tabs.Content>
        </Tabs.Root>
      </Step>

      <div className="grid-2 even">
        <div className="card">
          <div className="card-head"><Bot size={15} color="var(--text-3)" /><h2>Agent tools</h2><span className="sub">MCP</span></div>
          {TOOLS.map(([name, what]) => (
            <div key={name} className="card-row"><code className="mono tool-name">{name}</code><span className="muted">{what}</span></div>
          ))}
        </div>
        <div className="card">
          <div className="card-head">
            <Globe size={15} color="var(--text-3)" /><h2>HTTP endpoints</h2><span className="sub mono">/v1/{memory}</span>
            <div className="grow" />
            <a href="/docs" target="_blank" rel="noreferrer" className="row small">OpenAPI <ArrowUpRight size={14} /></a>
          </div>
          {ENDPOINTS.map(([verb, path, what]) => (
            <div key={path} className="card-row">
              <span className={`verb ${verb.toLowerCase()}`}>{verb}</span>
              <code className="mono" style={{ minWidth: 72 }}>{path}</code>
              <span className="muted">{what}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
