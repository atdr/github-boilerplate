# Prints, one per line, the events the workflow on stdin runs on: the keys or
# items of its top level `on:`, whichever of the three forms it takes (a single
# event, a list of events, or a mapping of events to their filters). Mentions of
# an event anywhere else, in a comment, a name or a step, never count. Keys may
# be quoted or spaced before the colon, a trailing comment is dropped, and CRLF
# endings are accepted.
#
# A declaration this line based reading cannot be sure of prints `?<reason>`
# instead: a flow mapping, a flow list over several lines, a block scalar, an
# anchor or alias, or no `on:` at all. configure.sh stops on that rather than
# guess, since a wrong guess either sends a policy that blocks the workflow or
# withholds one it needs.
#
# Not a YAML parser, so configure.sh needs nothing beyond awk. POSIX awk only:
# macOS ships BWK awk, which has no gensub.

function trim(value) {
	sub(/^[ \t]+/, "", value)
	sub(/[ \t]+$/, "", value)
	return value
}

function unquote(value) {
	value = trim(value)
	if (value ~ /^".*"$/ || value ~ /^'.*'$/)
		value = substr(value, 2, length(value) - 2)
	return value
}

function indent(line) {
	match(line, /^[ \t]*/)
	return RLENGTH
}

# One event name, or a `?` line where it is not a plain word.
function event(value) {
	value = unquote(value)
	if (value ~ /^[A-Za-z_]+$/)
		print value
	else
		print "?on: cannot read event " value
}

{
	line = $0
	# A workflow committed with CRLF endings decodes with a \r on every line.
	sub(/\r$/, "", line)
	sub(/[ \t]+#.*/, "", line)
	sub(/^[ \t]*#.*/, "", line)
	if (line ~ /^[ \t]*$/)
		next
	depth = indent(line)
}

# YAML allows a block list under `on:` without indenting its items.
depth == 0 && in_on && line ~ /^-/ {
	event(substr(line, 2))
	next
}

# Any key at column 0 ends the `on:` block; `on:` itself starts it.
depth == 0 {
	in_on = 0
	if (match(line, /^(on|"on"|'on')[ \t]*:/)) {
		seen = 1
		rest = trim(substr(line, RLENGTH + 1))
		if (rest == "")
			in_on = 1
		else if (rest ~ /^\[.*\]$/) {
			n = split(substr(rest, 2, length(rest) - 2), items, ",")
			for (i = 1; i <= n; i++)
				if (trim(items[i]) != "")
					event(items[i])
		} else if (rest ~ /^[[{|>&*!]/)
			print "?on: not a single event, a one line list or a block"
		else
			event(rest)
	}
	item_indent = -1
	next
}

!in_on { next }

# The first line under `on:` fixes the indent of its events.
item_indent < 0 { item_indent = depth }

depth > item_indent { next }

depth < item_indent {
	print "?on: uneven indent"
	next
}

{
	item = trim(line)
	if (item ~ /^-/) {
		event(substr(item, 2))
	} else if (match(item, /^("[^"]*"|'[^']*'|[^:]*)[ \t]*:/)) {
		value = trim(substr(item, RLENGTH + 1))
		item = substr(item, 1, RLENGTH - 1)
		# An event's filters sit under it, or `{}`; an anchor or alias does not.
		if (value != "" && value != "{}" && value != "null" && value != "~")
			print "?on: cannot read the value of " trim(item)
		event(item)
	} else
		print "?on: cannot read " item
}

END {
	if (!seen)
		print "?on: not found"
}
