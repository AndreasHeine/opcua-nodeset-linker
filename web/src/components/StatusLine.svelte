<script lang="ts">
  import { translate, type Locale } from "../i18n/index";
  import type { Status } from "../protocol";

  let { status, locale = "en" }: { status: Status; locale?: Locale } = $props();
</script>

<p class="status-line" data-status={status} role="status">{translate(locale, `status.${status}`)}</p>
