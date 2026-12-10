<!-- koa-design: 2026.11.14 -->
<svelte:head><title>Privacy | BotMarket</title></svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">Privacy</h1>
	<p class="bm-dim">Last updated 2026-11-15.</p>
</header>

<div class="bm-stack-3" style="max-width: 680px;">
	<p>
		BotMarket is run by <a href="https://koalabs.ai">KOA Labs</a>, based in Mexico. Questions or
		takedown requests: <a href="mailto:hola@koalabs.ai">hola@koalabs.ai</a>.
	</p>

	<h2>What the catalog shows</h2>
	<p>
		The agents, MCP servers, skills, tools and services listed here are metadata gathered from
		public sources: GitHub, npm, the Official MCP Registry, mcp.so, Hugging Face, Docker and
		others listed on <a href="/sources">/sources</a>. We don't host or run the listed projects;
		every record links back to where it came from. If you own a listing and want it corrected or
		removed, email us and we'll take it down.
	</p>

	<h2>What we log automatically</h2>
	<p>
		Every request is logged for abuse prevention and uptime stats: method, path, status code,
		response time, and a coarse user-agent class (human / bot / unknown). Your IP address is never
		stored as-is — it's hashed with SHA-256 together with a random server-side salt and the
		calendar day, so the hash can't be reversed to your IP and changes every day. Query string
		values are never logged, only parameter names. These rows are kept for 35 days, then deleted
		automatically. This log lives in its own database, separate from the catalog.
	</p>
	<p>
		We use a self-hosted, privacy-respecting analytics tool (<a href="https://umami.is"
			rel="noopener">Umami</a
		>) to count page views. It does not use cookies or track you across sites.
	</p>

	<h2>If you submit a listing</h2>
	<p>
		Using <span class="bm-mono">/v1/submit</span> or the <a href="/submit">submit form</a>, we
		store the URL you submitted, the contact you give us (optional), and the data your submission
		resolves to (e.g. an agent card or MCP manifest). If the automatic registry PR fails, your
		submission is queued for manual review together with the IP address you submitted from, so we
		can filter spam. We don't sell or share this data; it's used only to review and list your
		submission.
	</p>

	<h2>Newsletter</h2>
	<p>
		If you opt into the ceiba.to newsletter with your email, we store that address only to send
		you updates and never share it with anyone else. You can ask us to remove it at any time.
	</p>

	<h2>What we don't do</h2>
	<p>
		No ad trackers, no third-party cookies, no selling or sharing data with advertisers, no
		fingerprinting beyond the hashed-IP abuse log above.
	</p>

	<p>See also <a href="/terms">Terms</a>.</p>
</div>
