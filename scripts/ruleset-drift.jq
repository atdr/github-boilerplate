# Where a live ruleset (the input, as GitHub returns it) differs from $want
# (what scripts/ruleset.jq makes for the repo), as `  ruleset <name> <key>:
# live -> tracked` lines, none where they match.
#
# Compared on what $want sets: target, enforcement, the branches covered,
# bypass actors, which rules there are, each parameter $want gives a rule, and
# each required check by name. Lists are sorted, since their order means
# nothing.
#
# The limit: a parameter $want does not give is never reported, whatever its
# value. GitHub adds its own (today required_reviewers and
# require_extra_approval_for_unattributed_changes in pull_request), and
# counting them would make every repo drift each time it adds another. A rule
# $want does not have is reported.

def sorted: if type == "array" then sort else . end;

# GitHub leaves bypass_actors out for a caller who can't edit the ruleset, so
# an absent list is unreadable, never the empty one.
def shape: {target, enforcement,
  include: (.conditions.ref_name.include // [] | sort),
  exclude: (.conditions.ref_name.exclude // [] | sort),
  bypass_actors: (if has("bypass_actors")
    then .bypass_actors | map({actor_id, actor_type, bypass_mode}) | sort
    else "unreadable without admin access" end)};

# Every rule of a type, in case a ruleset holds more than one.
def rules($type): [.rules[]? | select(.type == $type)];

# {check name: [the app each requirement accepts it from]}
def checks: rules("required_status_checks")
  | map(.parameters.required_status_checks[]?)
  | group_by(.context)
  | map({key: .[0].context, value: (map(.integration_id
      | if . == null then "any app" else "app \(.)" end) | unique)})
  | from_entries;

def drift:
  . as $live
  | (shape as $l | $want | shape | to_entries[]
      | select($l[.key] != .value)
      | "\(.key): \($l[.key] | tojson) -> \(.value | tojson)"),
    ([$live.rules[]?.type] as $l | [$want.rules[].type] as $w
      | (($w - $l | unique[] | "rule \(.): missing -> present"),
         ($l - $w | unique[] | "rule \(.): present -> none"))),
    ($want.rules[] | .type as $type
      | .parameters // {} | del(.required_status_checks) | to_entries[] | . as $param
      | [$live | rules($type)[] | .parameters[$param.key] | sorted
          | select(. != ($param.value | sorted))] | unique[]
      | "\($type) \($param.key): \(tojson) -> \($param.value | sorted | tojson)"),
    (($live | checks) as $l | ($want | checks) as $w
      | $l + $w | keys[]
      | if $l[.] == null then "required check \(.): missing -> required"
        elif $w[.] == null then "required check \(.): required -> not required"
        elif $l[.] != $w[.] then
          "required check \(.): from \($l[.] | join(" or ")) -> from \($w[.] | join(" or "))"
        else empty end);

drift | "  ruleset \($want.name) \(.)"
