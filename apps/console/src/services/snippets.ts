/** Samples a new project can send to the Mgmt BFF door. Values come from the lab form. */

export type CoreProcess = "gateway" | "face" | "vision" | "bff";

export type FormField = {
  name: string;
  value: string;
  file?: boolean;
};

export type SnippetCall = {
  id: string;
  label: string;
  /** BFF origin. Empty becomes http://127.0.0.1:8093. */
  origin: string;
  process: CoreProcess;
  method: "GET" | "POST";
  /** Path on the process, starting with /v1. */
  path: string;
  json?: unknown;
  form?: FormField[];
};

export type Snippets = {
  curl: string;
  python: string;
  javascript: string;
};

export function snippetOrigin(mgmtUrl: string): string {
  const trimmed = mgmtUrl.trim().replace(/\/$/, "");
  return trimmed || "http://127.0.0.1:8093";
}

export function doorUrl(call: Pick<SnippetCall, "origin" | "process" | "path">): string {
  const root = snippetOrigin(call.origin);
  const path = call.path.startsWith("/") ? call.path : `/${call.path}`;
  if (call.process === "bff") return `${root}${path}`;
  return `${root}/v1/core/${call.process}${path}`;
}

function shSingle(value: string): string {
  return `'${value.replace(/'/g, `'\\''`)}'`;
}

function pyStr(value: string): string {
  return JSON.stringify(value);
}

export function buildSnippets(call: SnippetCall): Snippets {
  const url = doorUrl(call);
  if (call.method === "GET" || (!call.json && !call.form?.length)) {
    return {
      curl: `curl -sS ${shSingle(url)} \\\n  -H ${shSingle("X-API-Key: $CORE_API_KEY")}`,
      python: [
        "import os",
        "import httpx",
        "",
        `url = ${pyStr(url)}`,
        'headers = {"X-API-Key": os.environ["CORE_API_KEY"]}',
        "response = httpx.get(url, headers=headers, timeout=60)",
        "response.raise_for_status()",
        "print(response.text)",
      ].join("\n"),
      javascript: [
        `const url = ${JSON.stringify(url)};`,
        "const response = await fetch(url, {",
        "  headers: { \"X-API-Key\": process.env.CORE_API_KEY ?? \"\" },",
        "});",
        "if (!response.ok) throw new Error(await response.text());",
        "console.log(await response.text());",
      ].join("\n"),
    };
  }
  if (call.form?.length) {
    const curlParts = [
      `curl -sS -X POST ${shSingle(url)} \\`,
      `  -H ${shSingle("X-API-Key: $CORE_API_KEY")} \\`,
    ];
    call.form.forEach((field, index) => {
      const value = field.file ? `@${field.value || "file.bin"}` : field.value;
      const line = `  -F ${shSingle(`${field.name}=${value}`)}`;
      curlParts.push(index === call.form!.length - 1 ? line : `${line} \\`);
    });
    const pyFiles = call.form
      .filter((field) => field.file)
      .map((field) => {
        const filename = field.value || "file.bin";
        return `    (${pyStr(field.name)}, (${pyStr(filename)}, open(${pyStr(filename)}, "rb")))`;
      });
    const pyData = call.form
      .filter((field) => !field.file)
      .map((field) => `    (${pyStr(field.name)}, ${pyStr(field.value)})`);
    const jsLines = ['const form = new FormData();'];
    for (const field of call.form) {
      if (field.file) {
        const filename = field.value || "file.bin";
        jsLines.push(
          `form.append(${JSON.stringify(field.name)}, new Blob(["<${filename} bytes>"]), ${JSON.stringify(filename)});`,
        );
      } else {
        jsLines.push(`form.append(${JSON.stringify(field.name)}, ${JSON.stringify(field.value)});`);
      }
    }
    return {
      curl: curlParts.join("\n"),
      python: [
        "import os",
        "import httpx",
        "",
        `url = ${pyStr(url)}`,
        'headers = {"X-API-Key": os.environ["CORE_API_KEY"]}',
        "files = [",
        pyFiles.join(",\n"),
        "]",
        "data = [",
        pyData.join(",\n"),
        "]",
        "response = httpx.post(url, headers=headers, data=data or None, files=files or None, timeout=60)",
        "response.raise_for_status()",
        "print(response.text)",
      ].join("\n"),
      javascript: [
        `const url = ${JSON.stringify(url)};`,
        ...jsLines,
        "const response = await fetch(url, {",
        "  method: \"POST\",",
        "  headers: { \"X-API-Key\": process.env.CORE_API_KEY ?? \"\" },",
        "  body: form,",
        "});",
        "if (!response.ok) throw new Error(await response.text());",
        "console.log(await response.text());",
      ].join("\n"),
    };
  }
  const payload = JSON.stringify(call.json ?? {}, null, 2);
  return {
    curl: [
      `curl -sS -X POST ${shSingle(url)} \\`,
      `  -H ${shSingle("X-API-Key: $CORE_API_KEY")} \\`,
      `  -H ${shSingle("Content-Type: application/json")} \\`,
      `  -d ${shSingle(payload)}`,
    ].join("\n"),
    python: [
      "import os",
      "import httpx",
      "",
      `url = ${pyStr(url)}`,
      `body = ${payload}`,
      'headers = {"X-API-Key": os.environ["CORE_API_KEY"]}',
      "response = httpx.post(url, headers=headers, json=body, timeout=60)",
      "response.raise_for_status()",
      "print(response.text)",
    ].join("\n"),
    javascript: [
      `const url = ${JSON.stringify(url)};`,
      `const body = ${payload};`,
      "const response = await fetch(url, {",
      "  method: \"POST\",",
      "  headers: {",
      "    \"X-API-Key\": process.env.CORE_API_KEY ?? \"\",",
      "    \"Content-Type\": \"application/json\",",
      "  },",
      "  body: JSON.stringify(body),",
      "});",
      "if (!response.ok) throw new Error(await response.text());",
      "console.log(await response.text());",
    ].join("\n"),
  };
}
