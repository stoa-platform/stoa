#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

# AT-4 does not follow redirects. Count even empty IDs across the entire dump.
read_request_id() {
    # BSD awk truncates at NUL. Substitute a byte outside the ID alphabet.
    LC_ALL=C tr '\000' '!' < "$1" | LC_ALL=C awk '
        previous_id && /^[ \t]/ { folded = 1 }
        { previous_id = 0 }
        tolower($0) ~ /^x-stoa-request-id:/ {
            count++
            previous_id = 1
            sub(/^[^:]*:[ \t]*/, "")
            sub(/\r$/, "")
            sub(/[ \t]+$/, "")
            id = $0
        }
        END {
            if (count != 1 || folded || length(id) > 64 || id !~ /^[A-Za-z0-9._-]+$/ ||
                tolower(id) ~ /^(-|mock-req-id|null|none|unknown)$/)
                exit 1
            print id
        }
    '
}

# Never search JSON messages or retry invalid JSON as text.
logs_contain_request_id() {
    jq -Rne --arg id "$1" '
        def text_matches:
            # Only strip known tracing prefixes, never arbitrary message text.
            sub("^[ \t]*(?:[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]+)?Z[ \t]+)?"
                + "(TRACE|DEBUG|INFO|WARN|ERROR)[ \t]+(?:access_log: request completed[ \t]+)?"; "")
            # Mask quoted values so message text cannot introduce a field.
            | gsub("\"(?:[^\"\\\\]|\\\\.)*\""; "\"\"")
            | [splits("[ \t]+") | select(length > 0)]
            | all(.[]; test("^[A-Za-z_][A-Za-z0-9_.-]*=([^\" \t]+|\"\")$"))
              and (map(select(startswith("request_id="))) == [("request_id=" + $id)]);

        # fromjson keeps only the last value. On valid JSON, track key paths
        # in the original line, consuming quoted strings as whole tokens.
        def request_id_paths:
            foreach scan("\"(?:[^\"\\\\]|\\\\.)*\"[ \t\r]*:?|[{}\\[\\]]") as $token
                ([];
                 if $token == "{" or $token == "[" then . + [null]
                 elif $token == "}" or $token == "]" then .[:-1]
                 elif ($token | endswith(":")) then .[-1] = ($token | rtrimstr(":") | fromjson)
                 else . end;
                 select(($token | endswith(":")) and
                        (. == ["request_id"] or . == ["fields", "request_id"])));

        def record_matches:
            if test("^[ \t]*[\\[{]") then
                try ((fromjson | [.request_id, .fields.request_id?] - [null] | unique == [$id])
                     and ([request_id_paths] | length == (unique | length)))
                catch false
            else
                rtrimstr("\r") | text_matches
            end;

        # Drain the collector even after a match so its exit status remains reliable.
        reduce inputs as $line (false; . or ($line | record_matches))
    ' >/dev/null 2>&1
}
