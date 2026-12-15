<script lang="ts">
  import { escapeText, translate, type Locale } from "../i18n/index";
  import type { Finding } from "../protocol";
  import { page } from "../state/workspace";

  let {
    findings,
    page: current = $bindable(1),
    size = 25,
    locale = "en",
  }: { findings: Finding[]; page?: number; size?: number; locale?: Locale } = $props();

  const view = $derived(page(findings, current, size));
</script>

{#if findings.length === 0}
  <p>{translate(locale, "analysis.noFindings")}</p>
{:else}
  <ul class="findings">
    {#each view.shown as finding (finding.code + finding.message)}
      <li data-severity={finding.severity}>
        {escapeText(finding.message)}
        {#if finding.rule_id !== undefined && finding.rule_id !== null}
          · {escapeText(translate(locale, "analysis.rules", { ruleId: finding.rule_id, clause: String(finding.clause ?? "") }))}
        {/if}
        {#if finding.waived}[waived]{/if}
      </li>
    {/each}
  </ul>
  <div class="pagination">
    <button onclick={() => (current = Math.max(1, current - 1))} disabled={current <= 1}>
      {translate(locale, "pagination.previous")}
    </button>
    <span>{translate(locale, "pagination.page", { page: current, pages: view.pages })}</span>
    <button onclick={() => (current = Math.min(view.pages, current + 1))} disabled={current >= view.pages}>
      {translate(locale, "pagination.next")}
    </button>
  </div>
  <p class="subtitle">{translate(locale, "pagination.bounded", { shown: view.shown.length, total: findings.length })}</p>
{/if}
