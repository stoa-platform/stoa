#!/usr/bin/env bash
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

# Read curl's header dump. Count even empty occurrences before accepting an ID.
read_request_id() {
    LC_ALL=C awk '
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
            if (count != 1 || folded || length(id) > 64 || id !~ /^[A-Za-z0-9._-]+$/)
                exit 1
            print id
        }
    ' "$1"
}

# Parse each record once. Never search JSON messages or retry invalid JSON as text.
logs_contain_request_id() {
    jq -Rne --arg id "$1" '
        def text_matches:
            # Mask quoted values so message text cannot introduce a field.
            gsub("\"(?:[^\"\\\\]|\\\\.)*\""; "\"\"")
            | [splits("[ \t]+") | select(length > 0)]
            | if (.[0] // "" | test("^(TRACE|DEBUG|INFO|WARN|ERROR)$")) then .[1:] else . end
            | all(.[]; test("^[A-Za-z_][A-Za-z0-9_.-]*=([^\" \t]+|\"\")$"))
              and any(.[]; . == ("request_id=" + $id));

        any(inputs;
            if test("^[ \t]*[\\[{]") then
                fromjson? | objects | (.request_id == $id or .fields.request_id? == $id)
            else
                rtrimstr("\r") | text_matches
            end
        )
    ' >/dev/null 2>&1
}
