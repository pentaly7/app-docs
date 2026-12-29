# Other flows: what do the short flows do? {#other-flows}

This page has one section for each short flow. Back to the [start page](index.html).

@answer scope="Dev Guide · billing gateway"

## GET /reload-config: loads the response code map again {#reload-config}

1. The middleware compares `api_key` (`internal/server/auth.go:22-35`).
2. `rcstore.Store` reads all rows of `PARTNER_RC_MAP` into a new map.
3. The new map replaces the old one in one step, so running requests keep a complete map.

@from-facts errors:reload-config

@from-facts side-effects:reload-config
