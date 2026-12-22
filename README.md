# Autonomous Opportunity Scout

A scheduled research agent for the 100 CNY micro-business experiment.

## What it does
- Runs every 10 minutes through GitHub Actions (scheduled runs can be delayed by GitHub).
- Searches public web results for small-business service demand.
- Uses a DeepSeek-compatible chat-completions API to score evidence and choose a next research action.
- Commits a cycle report and persistent state to this repository.
- Keeps a strict ledger. Leads, estimates, and proposals are never counted as revenue.

## Current limits
This first version is a research-and-planning loop, not an unrestricted sales agent. It cannot send email, create marketplace listings, accept payments, or spend money. Those capabilities require separate authorized integrations and credentials. It must not claim to have contacted a customer or earned money unless there is verifiable evidence.

## Required one-time setup
In GitHub, open **Settings → Secrets and variables → Actions → New repository secret**:
- Name: `DEEPSEEK_API_KEY`
- Value: a valid DeepSeek API key compatible with `https://api.deepseek.com/chat/completions`

Optional repository variables under **Settings → Secrets and variables → Actions → Variables**:
- `DEEPSEEK_BASE_URL` (default `https://api.deepseek.com`)
- `DEEPSEEK_MODEL` (default `deepseek-chat`)

Do not put API keys in source files, commits, issues, or chat messages. A token used inside DeepSeek Harness is not automatically available to this workflow; it must be a valid API credential configured as a GitHub Actions secret.

## Schedule
Workflow: `.github/workflows/autonomous-agent.yml`
Schedule: `*/10 * * * *` (UTC). GitHub documents that scheduled workflows can be delayed under load and may be disabled in inactive public repositories. The agent commits each cycle to keep its repository active, but GitHub does not provide a hard real-time guarantee.

## Money
The ledger starts at 0 received, 0 spent, and 0 verified revenue. The 100 CNY figure is an experiment cap only; this repository does not hold funds or payment credentials.
