import { globSync, readFileSync } from "node:fs"
import path from "node:path"

const root = path.join(import.meta.dirname, "..", "skills")

// The plugin API of OpenCode v2 can add one skill at a time, but not a folder
// of skills. So this file reads each SKILL.md and parses its frontmatter.
const skills = globSync("*/*/SKILL.md", { cwd: root }).map((file) => {
  const [, frontmatter, content] = readFileSync(path.join(root, file), "utf8").match(/^---\r?\n(.*?)\r?\n---\r?\n(.*)$/s)
  const { name, description, "disable-model-invocation": manualOnly } = Bun.YAML.parse(frontmatter)
  return { id: name, name, description, path: path.join(root, file), content, ...(manualOnly && { autoinvoke: false }) }
})

export default {
  id: "yz",
  async setup(ctx) {
    await ctx.skill.transform((editor) => {
      // Skip an ID that exists, so that a skill of the user or of the project
      // is used in place of the packaged skill with the same name.
      for (const skill of skills) if (!editor.get(skill.id)) editor.add(skill)
    })
  },
}
