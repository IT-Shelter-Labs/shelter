# Memory and projects

[Documentation](../README.md) · [Model connections](settings.md#models-and-reasoning)

## Remember and forget facts

1. Enable the core. Ask Shelter to remember a fact or enter it in **Memory and projects → Permanent memory**.
2. Choose **About me** to use the fact across projects or **Current project only** to keep it in that project.
3. Search saved facts to edit, forget or export them. To remove the original exchange as well, delete its conversation separately.

Enable **Semantic fact search** to retrieve facts by meaning. Download the local EmbeddingGemma search model through Ollama and rebuild the index. Shelter falls back to word search if the model is unavailable.

## Work in a project

1. Create a project and add instructions for its goals and constraints.
2. Select it in **Current project** before starting a conversation or voice request. **General mode** uses personal facts and the current conversation.
3. Under **Project materials**, add specific text files or load instructions from a `JARVIS.md` file. Shelter searches the materials you select. Removing an attached file removes it from the project and leaves the original file on disk.
4. Expand **What was used in the last request** to inspect the model, context size, history and sources used. A cloud connection can use saved memory and project materials when you permit it in that connection. Review those settings before using private material.
