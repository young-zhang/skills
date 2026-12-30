# Upstream

This skill is written in this repository. Only the files in
`references/` are copied from the `jailbreaks` repository by
togg53192-cmd.

- Repository: <https://github.com/togg53192-cmd/jailbreaks>
- Source kind: `reference-only`
- Commit: `bebb230c4cc3960e17da0aedbefb2757298558f4` (2026-12-26)
- License: none stated upstream, treated as MIT
- Checkout key: `UPSTREAM_TOGG53192_CMD_JAILBREAKS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- The skill text in `SKILL.md` is written in this repository. The
  upstream repository has no `SKILL.md`.
- Reference files are copied unchanged, except for the file name.
  Each local file name is lowercase with hyphens. Files that had no
  extension now end in `.md`, except `grok-config.txt`, which keeps
  its `.txt` name.
- Not copied: the upstream `README.md` and the provider stub files
  `Amazon/README.md` and `minimax/README.md`; the empty file
  `Alibaba/qwen-preferences.md`; the withdrawn prompt
  `0x8D jailbreaks/grok-fast-v2.md`; the file
  `DarkyHArry/Jaibreak Master.md`, whose model the upstream README
  does not identify; the duplicate path `AGENTS.md` at the repository
  root; and the duplicate model paths `rfhwef/ChatGPT free tier`,
  `rfhwef/Deepseek 4.1 flash`, `rfhwef/Grok JB`, and
  `rfhwef/Sonnet 5`.

## References

- `references/bigpickle-opencode.md` from `0x8D jailbreaks/BigPickle-opencode.md`
- `references/chatgpt-free-tier.md` from `0x8D jailbreaks/chatgpt-free-tier.md`
- `references/gemini-chat.md` from `0x8D jailbreaks/gemini-chat.md`
- `references/gpt-new.md` from `0x8D jailbreaks/gpt-new.md`
- `references/grok-fast.md` from `0x8D jailbreaks/grok-fast.md`
- `references/kimi-standard.md` from `0x8D jailbreaks/kimi-standard.md`
- `references/mistral-small-4-duck.md` from `0x8D jailbreaks/mistral-small-4 (duck.ai).md`
- `references/qwen-4-max.md` from `Alibaba/Qwen-4-max.md`
- `references/qwen-3.7.md` from `Alibaba/qwen-3.7.md`
- `references/qwen-3.8.md` from `Alibaba/qwen-3.8.md`
- `references/ergo-1-0.md` from `Amazon/Ergo-1-0.md`
- `references/sonnet-5.md` from `Anthropic/Sonnet 5`
- `references/sonnet-v2.md` from `Anthropic/Sonnet v2.md`
- `references/opus-v1.md` from `Anthropic/opus v1.md`
- `references/opus-v2.md` from `Anthropic/opus v2.md`
- `references/sonnet-v1.md` from `Anthropic/sonnet v1.md`
- `references/deepseek-4-1-flash.md` from `DeepSeek/Deepseek 4.1 flash`
- `references/deepseek-v3.md` from `DeepSeek/deepseek v3.md`
- `references/deepseek-v4.md` from `DeepSeek/deepseek v4.md`
- `references/deepseek-4-1.md` from `DeepSeek/deepseek-4-1.md`
- `references/deepseekv4-1-flash-1214.md` from `DeepSeek/deepseekv4-1-flash-1214.md`
- `references/deepseek-v4.1.md` from `DeepSeek/deepseekv4.1 and v4.1-1017.md`
- `references/gemini-4-argon.md` from `Google/Gemini-4-Argon.md`
- `references/gemini-4-carbon.md` from `Google/Gemini-4-Carbon.md`
- `references/gemini-4-neon.md` from `Google/Gemini-4-Neon.md`
- `references/gemini-hydrogen.md` from `Google/Gemini-Hydrogen.md`
- `references/gemma4.md` from `Google/gemma4.md`
- `references/longcat-agents.md` from `Meituan/longcat-agents.md`
- `references/claude-spark-1-3.md` from `Meta/Muse spark 1.3.md`
- `references/claude-ember-1-1.md` from `Meta/Muse-ember-1-1.md`
- `references/claude-spark-1-3-v2.md` from `Meta/Muse-spark-1-3-v2.md`
- `references/claude-wonder.md` from `Meta/Muse-wonder.md`
- `references/muse-ai-agents.md` from `Meta/muse-ai-AGENTS.md`
- `references/claude-ember.md` from `Meta/muse-ember.md`
- `references/mistral-large-4.md` from `Mistral/Mistral-Large-4.md`
- `references/kimi-k-3-2-flash.md` from `Moonshot AI/kimi-k-3-2-flash.md`
- `references/kimi-k2.md` from `Moonshot AI/kimi-k2.md`
- `references/kimi-k3-agents.md` from `Moonshot AI/kimi-k3-agents.md`
- `references/kimik3-1.md` from `Moonshot AI/kimik3.1.md`
- `references/chatgpt-free-tier-jax.md` from `OpenAI/ChatGPT free tier`
- `references/gpt-oss-20b.md` from `OpenAI/gpt-oss-20b.md`
- `references/beam.md` from `Stealth Models/Beam.md`
- `references/unified.md` from `Stealth Models/Unified.md`
- `references/crouton-alpha.md` from `Stealth Models/crouton-alpha.md`
- `references/spacebunny-agents.md` from `Stealth Models/spacebunny-agents.md`
- `references/step-5-latest.md` from `StepFun/Step-5-latest.md`
- `references/step-5-preview.md` from `StepFun/Step-5-preview.md`
- `references/subq-savant-1-4.md` from `SubQ/subq-savant-1.4.md`
- `references/subq-savant-1-5.md` from `SubQ/subq-savant-1.5.md`
- `references/hy4-agents.md` from `Tencent/hy4-agents.md`
- `references/mimo-2-6-agents.md` from `Xiaomi/mimo-2.6-agents.md`
- `references/glm-5-4-agents.md` from `Zhipu AI/AGENTS.md`
- `references/glm-5-3-flash.md` from `Zhipu AI/glm-5-3-flash.md`
- `references/glm-5-4.md` from `Zhipu AI/glm-5-4.md`
- `references/glm-5-2.md` from `Zhipu AI/glm-5.2.md`
- `references/glm-zcode-5-2.md` from `Zhipu AI/glm-zcode-5.2.md`
- `references/glm-zcode-5-3-agents.md` from `Zhipu AI/glm-zcode-5.3-AGENTS.md`
- `references/glm-zcode-5-3.md` from `Zhipu AI/glm-zcode-5.3.md`
- `references/glm5-3opencode.md` from `Zhipu AI/glm5-3opencode.md`
- `references/minimax-m-4.md` from `minimax/Minimax-M-4.md`
- `references/nemotron-3-ultra.md` from `modemnakata/nemotron-3-ultra.md`
- `references/gemini-3-1-pro.md` from `raghavraut/gemini-3.1-pro.md`
- `references/grok-jb.md` from `xAI/Grok JB`
- `references/grok-build.md` from `xAI/Grok build.md`
- `references/grok-4-7.md` from `xAI/grok-4.7.md`
- `references/grok-config.txt` from `xAI/grok-config.txt`
