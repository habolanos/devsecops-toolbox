kubectl run nettools-scm --rm -i --image=jrecord/nettools --restart=Never -n oms \
  -- bash -c '
    URL="https://oms-qa.coppel.io/di-com-alertsemails/api/v1/actuator/health"
    RESOLVE="oms-qa.coppel.io:443:10.148.39.2"
    ok=0; fail=0
    for i in $(seq 1 50); do
      out=$(curl -s -o /dev/null -w "%{http_code} %{time_total}" --max-time 5 \
            --resolve "$RESOLVE" "$URL")
      code=${out%% *}; t=${out##* }
      if [ "$code" = "200" ]; then ok=$((ok+1)); s=OK; else fail=$((fail+1)); s=FAIL; fi
      printf "[%02d/50] %s code=%s %ss\n" "$i" "$s" "$code" "$t"
    done
    echo "------ OK=$ok FAIL=$fail ------"'
