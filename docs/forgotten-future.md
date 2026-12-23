# Forgotten Future public chat and story tools

The website embeds the shared Clevertree room with `c=forgotten-future`. The room's web client and the MCP chat tools share Ergo channel `#forgotten-future`. The composer uses the existing public-room notice and visitor identity flow.

## Release order

1. On the production Ergo network, use an existing authenticated **clevertree** connection to join and register `#forgotten-future` with `/msg ChanServ REGISTER #forgotten-future`. Verify the result with `/msg ChanServ INFO #forgotten-future`. Grant additional registered creator accounts operator status only when supplied by the owner. Verify the room modes and shared history.
2. Publish the reviewed GitLab story snapshot. Set `FF_PUBLIC_GIT_REPO` on Chat to a read-only GitLab mirror of `ff-story`, and `FF_PUBLIC_COMMIT` to the reviewed commit on the published branch. The website build takes the same `FF_PUBLIC_COMMIT`. The website and MCP read `public-reference/faq.json` from that commit.
3. Deploy the reviewed Chat feature through the usual release mechanism. Confirm that `GET /mcp/ff-story?health=1` and `/fronts/room/live.html?c=forgotten-future` work on the planned Chat origin. Set `FF_STORY_MCP_UPSTREAM` on Gateway to that Chat origin or the loopback listener on a shared node. Clients use `/api/mcp/ff-story`.
4. Validate the website on an allowed staging origin with `NEXT_PUBLIC_FF_CHAT_ORIGIN`. Use synthetic data for moderation, retries and chat tests before setting `FF_ALLOW_MCP_CHAT_POSTS=1` on production. Leave it unset to pause guest MCP posts while public reading remains available.

The Git object allowlist covers the FAQ, chapter files and index, published manuscripts, synopsis, master timeline, and supported artwork or media. File listings are paginated. Text reads are bounded. Binary reads give metadata and a GitLab link at the pinned commit. Story outlines distinguish planned events and edition-specific draft excerpts. Keep unpublished changes outside the pinned public commit.

Use the same `request_id` for a retry. Each Chat process accepts at most four guest send attempts per minute and deduplicates request IDs and matching message text for ten minutes. The limiter resets on service restart. Each guest post must receive a matching IRC echo. IRC moderation remains authoritative.

## Staging checks

Run `python3 -m unittest discover -s tests -p test_ff_public.py`. Point staging at an isolated Ergo instance and a fixed test commit. Call `get_faq`, read a Markdown file and a binary file, and compare default, chapter-limited and draft-only outlines. Try private files and a different channel. Send a short synthetic message and check the IRC client and the web log. Reply through IRC and check MCP history. Reuse its request ID, exhaust the guest rate limit, and set temporary moderated mode in the staging room to verify that guest posts are rejected.
