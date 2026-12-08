# ChatGPT & Remote MCP Integration Guide (`CHATGPT_MCP_SETUP.md`)

Printy Plugin supports **three separate AI integration methods** depending on your ChatGPT/OpenAI or IDE client.  
**Do not confuse Custom GPT Actions (REST/OpenAPI) with Remote MCP Connections (`/mcp`).**

---

## Method A: Remote MCP Server in ChatGPT (Supported Plans / Developer Mode Connectors)

Use this when connecting ChatGPT directly to the **Streamable HTTP MCP endpoint**:

1. **MCP Endpoint URL:**
   ```text
   https://printy-plugin.onrender.com/mcp
   ```
2. **Authentication Type:** `Bearer Token` (`Authorization: Bearer <MCP_AUTH_TOKEN>`)
3. **Protocol Flow Supported:**
   - Transport: Streamable HTTP (`stateless_http=True`)
   - Lifecycle: `initialize` (`protocolVersion: 2024-11-05`) -> `notifications/initialized` -> `tools/list` -> `tools/call`
4. **Exposed MCP Tools (`7`):**
   - `list_print_templates`
   - `generate_print_design`
   - `validate_prepress`
   - `assess_face_drift_risk`
   - `generate_multi_size_campaign`
   - `generate_vdp_batch`
   - `export_to_coreldraw`

---

## Method B: OpenAI Responses API Remote MCP Integration

For custom applications calling the OpenAI Responses API with Printy Plugin as a remote MCP tool server:

```python
from openai import OpenAI

client = OpenAI()

response = client.responses.create(
    model="gpt-5",
    tools=[
        {
            "type": "mcp",
            "server_label": "printy_plugin",
            "server_url": "https://printy-plugin.onrender.com/mcp",
            "headers": {
                "Authorization": "Bearer <YOUR_MCP_AUTH_TOKEN>"
            },
            "require_approval": "never",
        }
    ],
    input="Generate an A5 Marathi + English print flyer using modern_offer_flyer for Shree Electronics Pune.",
)
print(response.output_text)
```

---

## Method C: ChatGPT Custom GPT Actions (REST + OpenAPI — Separate from MCP)

Use this on any ChatGPT Plus/Team plan via **Explore GPTs -> Create -> Configure -> Actions**:

1. **Import OpenAPI Schema URL:**
   ```text
   https://printy-plugin.onrender.com/openapi.json
   ```
2. **Configure Action Authentication:**
   - Authentication Type: **API Key**
   - Auth Type: **Bearer**
   - API Key: `<YOUR_API_AUTH_TOKEN>`
3. **Note on `/download/{filename}` in Custom GPTs:**
   - Because `/download/{filename}` is protected by `API_AUTH_TOKEN` in production, automated backend clients pass `Authorization: Bearer <API_AUTH_TOKEN>` when fetching PDFs/ZIPs.
4. **Instructions:** Paste the **Role**, **Non-Negotiable Print Rules**, and workflow from `skills/creative-director/SKILL.md` and specialist `skills/*/SKILL.md` files into your Custom GPT's Instructions.

---

## IDE / Desktop MCP Clients (Antigravity, Cursor, Claude Code)

**Antigravity / Cursor (`mcp.json`):**
```json
{
  "mcpServers": {
    "print-design-plugin": {
      "url": "https://printy-plugin.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_MCP_AUTH_TOKEN>"
      }
    }
  }
}
```

**Claude Code CLI:**
```bash
claude mcp add --transport http print-design-plugin https://printy-plugin.onrender.com/mcp \
  --header "Authorization: Bearer <YOUR_MCP_AUTH_TOKEN>"
```
