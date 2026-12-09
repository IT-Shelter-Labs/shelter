<script lang="ts">
  import { Search } from "@lucide/svelte";
  import PhraseTester from "../commands/PhraseTester.svelte";
  import { t as uiText } from "../../lib/i18n.svelte";
  import { findCommandExamples } from "../../lib/commandExamples";

  let query = $state("");
  let tester: PhraseTester;
  const groups = $derived(findCommandExamples(query, uiText));
</script>

<p class="dim small">{uiText("Выберите пример или введите свою фразу. Проверка покажет, как её понял Джарвис, но не запустит команду.")}</p>
<label class="search">
  <Search size={14} />
  <input type="search" bind:value={query} placeholder={uiText("Найти пример команды")} aria-label={uiText("Найти пример команды")} />
</label>
{#if groups.length}
  <div class="tips">
    {#each groups as group (group.group)}
      <div>
        <b>{uiText(group.group)}</b>
        {#each group.items as phrase (phrase)}
          <button type="button" class="phrase" onclick={() => tester.selectPhrase(phrase)}>«{uiText(phrase)}»{#if uiText(phrase) !== phrase}<span class="spoken" lang="ru"> · {phrase}</span>{/if}</button>
        {/each}
      </div>
    {/each}
  </div>
{:else}
  <p class="dim small" role="status">{uiText("Нет подходящих примеров. Свою фразу всё равно можно проверить ниже.")}</p>
{/if}
<PhraseTester bind:this={tester} localOnly />

<style>
  .small { font-size: 12.5px; }
  .search { display: flex; align-items: center; gap: 8px; margin: 9px 0; color: var(--text-3); }
  .search input { flex: 1; min-width: 0; }
  .tips { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin: 0 0 14px; }
  .tips b { display: block; font-size: 13px; color: var(--accent-2); margin-bottom: 2px; }
  .phrase {
    display: block; text-align: left; border: none; background: transparent; color: var(--text-2);
    font: inherit; font-size: 13px; padding: 4px 6px; margin: 0 -6px; border-radius: 7px; cursor: pointer;
  }
  .spoken { color: var(--text-3); }
  .phrase:hover, .phrase:focus-visible { background: var(--hover); color: var(--text); }
</style>
