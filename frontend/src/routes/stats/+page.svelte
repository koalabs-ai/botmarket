<script lang="ts">
  let data: {
    enabled: boolean;
    total: number;
    totals: Record<string, number>;
    by_day: Array<Record<string, number | string>>;
  } | null = null;
  let error = false;

  async function load() {
    try {
      const res = await fetch('/v1/stats/traffic?days=30');
      data = await res.json();
    } catch {
      error = true;
    }
  }
  load();
</script>

<svelte:head>
  <title>Stats — BotMarket</title>
  <meta name="description" content="Public traffic aggregates for BotMarket." />
</svelte:head>

<main>
  <h1>Traffic Stats</h1>
  {#if error}
    <p>Failed to load stats. Try again later.</p>
  {:else if data}
    <p><strong>Total requests (last {data.days} days):</strong> {data.total.toLocaleString()}</p>
    {#if data.enabled}
      <table>
        <thead>
          <tr>
            <th>Source</th>
            <th>Requests</th>
          </tr>
        </thead>
        <tbody>
          {#each Object.entries(data.totals) as [key, value]}
            <tr>
              <td>{key}</td>
              <td>{value.toLocaleString()}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      {#if data.by_day.length > 0}
        <h2>Daily breakdown</h2>
        <table>
          <thead>
            <tr>
              <th>Day</th>
              <th>Total</th>
              <th>Human</th>
              <th>Bot</th>
              <th>KOA</th>
              <th>API</th>
              <th>MCP</th>
            </tr>
          </thead>
          <tbody>
            {#each data.by_day as day}
              <tr>
                <td>{day.day}</td>
                <td>{(day.total as number).toLocaleString()}</td>
                <td>{(day.human as number).toLocaleString()}</td>
                <td>{(day.bot as number).toLocaleString()}</td>
                <td>{(day.koa as number).toLocaleString()}</td>
                <td>{(day.api as number).toLocaleString()}</td>
                <td>{(day.mcp as number).toLocaleString()}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    {:else}
      <p>Traffic stats are not enabled yet.</p>
    {/if}
  {:else}
    <p>Loading...</p>
  {/if}
</main>
