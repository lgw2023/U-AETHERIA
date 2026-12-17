failed=0
function h09_validate_stage() {
 local name="$1" code=0
 shift
 print "$(date -Iseconds) $name start" >>logs/checks.txt
 "$@" >"logs/$name.log" 2>&1 || code=$?
 print "$(date -Iseconds) $name $code" >>logs/checks.txt
 print "$name　$code"
 if (( code ));then tail -16 "logs/$name.log"; failed=1;fi
}
