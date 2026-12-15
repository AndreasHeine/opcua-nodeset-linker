<script lang="ts">
  import { escapeText, interpolate, translate, type Locale } from "./i18n/index";
  import {
    commitPolicy,
    DEFAULT_POLICY,
    importCompareFile,
    importFiles,
    removeFile,
    reset as resetSession,
    run,
    session,
  } from "./state/session";
  import {
    canRun,
    gate,
    isFresh,
    STEPS,
    type StepId,
  } from "./state/workspace";
  import StatusLine from "./components/StatusLine.svelte";
  import Findings from "./components/Findings.svelte";

  let locale = $state<Locale>("en");
  let openStep = $state<StepId>(1);
  let draftConfig = $state(DEFAULT_POLICY);
  let explainQuery = $state("JobStateEnum");
  let waiveRules = $state("");
  let findingPage = $state(1);

  const t = (key: string, params?: Record<string, string | number>): string =>
    translate(locale, key, params);

  /** The reason the current step cannot run, or empty when nothing blocks it. */
  const gateText = $derived.by(() => {
    if ($session.running !== null) return t("gate.running");
    const step = STEPS.find((entry) => entry.id === openStep);
    if (step === undefined) return "";
    if (gate($session.workspace, step.id) !== "ok") return t(`gate.step.${step.id}`);
    if ($session.workspace.stale.includes(step.operation)) return t("gate.stale");
    return "";
  });

  function onFiles(event: Event): void {
    const input = event.target as HTMLInputElement;
    importFiles([...(input.files ?? [])]);
    input.value = "";
  }

  function onCompareSide(event: Event, side: "old" | "new"): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (file === undefined) return;
    importCompareFile(file, side);
    input.value = "";
  }

  function reset(): void {
    resetSession();
    draftConfig = $session.workspace.configText;
    openStep = 1;
  }
</script>

<div class="shell">
  <header>
    <div>
      <h1>{t("app.title")}</h1>
      <p class="subtitle">{t("app.subtitle")}</p>
    </div>
    <div>
      <label>
        {t("app.language")}
        <select bind:value={locale}>
          <option value="en">English</option>
          <option value="de">Deutsch</option>
        </select>
      </label>
      <button onclick={reset}>{t("app.reset")}</button>
    </div>
  </header>

  <ol class="step-list" id="wizard">
    {#each STEPS as step (step.id)}
      {@const workspace = $session.workspace}
      {@const result = workspace.results[step.operation]}
      {@const blocked = gate(workspace, step.id) !== "ok"}
      {@const fresh = isFresh(workspace, step.operation)}
      <li>
        <details
          class="step"
          id={`step-${step.id}`}
          open={openStep === step.id}
          ontoggle={(event) => {
            const details = event.currentTarget as HTMLDetailsElement;
            if (details.open) openStep = step.id;
          }}
        >
          <summary>
            <span>{step.id}. {t(`step.${step.id}.title`)}</span>
            {#if step.optional}<span class="badge" data-state="optional">{t("step.optional")}</span>{/if}
            {#if fresh}
              <span class="badge" data-state="done">{t("step.done")}</span>
            {:else if blocked}
              <span class="badge" data-state="blocked">{t("step.blocked")}</span>
            {:else}
              <span class="badge" data-state="stale">{t("step.stale")}</span>
            {/if}
          </summary>
          <div class="step-body">
            {#if gateText !== ""}<p class="gate" role="status">{escapeText(gateText)}</p>{/if}

            {#if step.id === 1}
              <div class="drop-zone">
                <label>
                  {t("files.import")}
                  <input type="file" multiple accept=".xml" onchange={onFiles} />
                </label>
                <p class="subtitle">{t("files.replace")}</p>
                {#if workspace.documents.length === 0}
                  <p>{t("files.none")}</p>
                {:else}
                  <ul class="document-list">
                    {#each workspace.documents as document (document.name)}
                      <li>
                        <span>{escapeText(document.name)} · {document.bytes.byteLength} B</span>
                        <button onclick={() => removeFile(document.name)}>{t("files.remove")}</button>
                      </li>
                    {/each}
                  </ul>
                {/if}
                {#if result !== undefined}
                  <StatusLine status={result.status} locale={locale} />
                  {#if result.status === "FAILED"}
                    <p class="subtitle">{escapeText(result.findings[0]?.message ?? "")}</p>
                  {:else}
                    <p>{escapeText(String(result.summary.nodes ?? 0))} {t("analysis.original")}</p>
                  {/if}
                {/if}
              </div>
            {:else if step.id === 2}
              <p class="subtitle">{t("roots.kinds")}</p>
              {#if result !== undefined}
                <p>{t("roots.matches", { count: Number(result.summary.root_count ?? 0), plural: "" })}</p>
                <pre>{escapeText((result.summary.roots as string[]).join("\n"))}</pre>
              {/if}
            {:else if step.id === 3}
              <label>
                {t("policy.mode")}
                <textarea
                  rows="8"
                  bind:value={draftConfig}
                  onchange={() => {
                    // Commit only on a real edit: blur after a run must not re-invalidate the
                    // result the run just produced.
                    commitPolicy(draftConfig);
                  }}
                ></textarea>
              </label>
              {#if workspace.configError !== null}
                <p class="config-error" role="status">{escapeText(workspace.configError)}</p>
              {/if}
            {:else if step.id === 4}
              {@const analysis = workspace.results.reduce}
              {#if analysis !== undefined}
                <StatusLine status={analysis.status} locale={locale} />
                <dl class="counts">
                  {#each Object.entries(analysis.summary) as [key, value]}
                    {#if typeof value === "number"}
                      <div><dt>{t(`analysis.${key}`)}</dt><dd>{value}</dd></div>
                    {/if}
                  {/each}
                </dl>
                <Findings findings={result?.findings ?? analysis.findings} bind:page={findingPage} locale={locale} />
              {/if}
            {:else if step.id === 5}
              <div>
                <label>{t("explain.query")}<input type="text" bind:value={explainQuery} /></label>
                <button
                  onclick={() => run("explain", { query: explainQuery })}
                  aria-disabled={!canRun(workspace, "explain")}
                >
                  {t("explain.ask")}
                </button>
              </div>
              {#if result !== undefined}
                <StatusLine status={result.status} locale={locale} />
                <pre>{escapeText(String(result.summary.text ?? ""))}</pre>
                <p>{t("explain.hops", { count: ((result.summary.hops as string[]) ?? []).length })}</p>
              {/if}
            {:else if step.id === 6}
              <label>
                {t("diff.old")}
                <input type="file" accept=".xml" onchange={(event) => onCompareSide(event, "old")} />
              </label>
              <label>
                {t("diff.new")}
                <input type="file" accept=".xml" onchange={(event) => onCompareSide(event, "new")} />
              </label>
              <label>{t("diff.waive")}<input type="text" bind:value={waiveRules} /></label>
              <p class="subtitle">{t("diff.notWaivable")}</p>
              {#if result !== undefined}
                <StatusLine status={result.status} locale={locale} />
                <p>{t("diff.gate", { status: String(result.summary.gate ?? result.status) })}</p>
                <Findings findings={result.findings} bind:page={findingPage} locale={locale} />
              {/if}
            {:else}
              <button
                onclick={() => run(step.operation, {}, waiveRules.split(/\s+/).filter(Boolean))}
                aria-disabled={!canRun(workspace, step.operation)}
              >
                {t(step.operation === "export_split" ? "export.split" : "export.run")}
              </button>
              {#if result !== undefined}
                <StatusLine status={result.status} locale={locale} />
                {#if result.artifacts.merged !== undefined}
                  <p>{t("export.written", { bytes: result.artifacts.merged.bytes })}</p>
                  <p>{t("export.hash", { hash: result.artifacts.merged.sha256 })}</p>
                {/if}
                {#if result.artifacts.files !== undefined}
                  <ul class="document-list">
                    {#each Object.entries(result.artifacts.files) as [name, artifact]}
                      <li><span>{escapeText(name)} · {artifact.bytes} B</span></li>
                    {/each}
                  </ul>
                {/if}
              {/if}
            {/if}

            {#if step.id === 2 || step.id === 3 || step.id === 4}
              <button onclick={() => run(step.operation)} aria-disabled={!canRun(workspace, step.operation)}>
                {t(`step.${step.id}.title`)}
              </button>
            {/if}
            {#if $session.running === step.operation}
              <p class="subtitle">{t("gate.cancelLate")}</p>
            {/if}
          </div>
        </details>
      </li>
    {/each}
  </ol>

  {#if $session.memoryBytes > 0}
    <p class="memory">{interpolate(t("app.memory"), { bytes: $session.memoryBytes })}</p>
  {/if}
</div>
