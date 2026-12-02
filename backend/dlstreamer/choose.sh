# Shared by demo.sh and watch.sh (sourced, run from the repo root): pick a video and the switches.
#
#   pick_video            prints the chosen video's path; fails on Cancel / empty answer
#   pick_switches         prints the switches that are on, e.g. "suspect lightbar clip lock"
#   apply_switches <on> <settings.yaml>   writes the settings file and exports EVD_CONFIG + EVD_OVERLAY
#
# A window (zenity) when there is a screen, else questions in the terminal.

DEFAULT_SWITCHES="suspect lightbar clip lock"   # = what the jury sees
OTHER_VIDEO="(another video from this computer...)"

has_window() { command -v zenity > /dev/null 2>&1 && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; }

unquote() {  # a file dragged into a terminal arrives in quotes
  local s="$1"
  s="${s%\'}"; s="${s#\'}"; s="${s%\"}"; s="${s#\"}"
  echo "$s"
}

pick_video() {
  local clips=() choice ans c
  for c in data/clips/*.mp4; do [ -f "$c" ] && clips+=("$(basename "${c%.mp4}")"); done
  if has_window; then
    choice="$(zenity --list --title="Which video?" --width=520 --height=600 --column="video" \
      "$OTHER_VIDEO" ${clips[@]+"${clips[@]}"} 2>/dev/null)" || return 1
    [ -n "$choice" ] || return 1
    if [ "$choice" = "$OTHER_VIDEO" ]; then
      zenity --file-selection --title="Video" --filename="$HOME/" \
        --file-filter="video | *.mp4 *.MP4 *.mkv *.mov *.MOV *.avi *.webm" 2>/dev/null || return 1
    else
      echo "$PWD/data/clips/$choice.mp4"
    fi
  else
    local i=1
    for c in ${clips[@]+"${clips[@]}"}; do echo "  $i) $c" >&2; i=$((i + 1)); done
    read -r -p "number, or a path to any video (drag it here; empty = stop): " ans
    ans="$(unquote "$ans")"
    [ -n "$ans" ] || return 1
    if [[ "$ans" =~ ^[0-9]+$ ]] && [ "$ans" -ge 1 ] && [ "$ans" -le "${#clips[@]}" ]; then
      echo "$PWD/data/clips/${clips[$((ans - 1))]}.mp4"
    else
      realpath "$ans"
    fi
  fi
}

pick_switches() {
  local ans
  if has_window; then
    zenity --list --checklist --title="What to show" --width=600 --height=360 --separator=" " \
      --column="on" --column="switch" --column="what it does" \
      TRUE suspect "amber SUSPECT box on the strongest vehicle not alerted yet" \
      TRUE lightbar "cyan LIGHTBAR box and the light-pulse graph" \
      TRUE clip "CLIP check: vehicles that look ordinary never alert" \
      TRUE lock "vehicle lock: an emergency vehicle stays alerted through short gaps" \
      FALSE idle "thin grey boxes on every ordinary vehicle (debug)" 2>/dev/null || echo "$DEFAULT_SWITCHES"
  else
    read -r -p "switches [$DEFAULT_SWITCHES] (+ idle; type the list you want, empty = default): " ans
    echo "${ans:-$DEFAULT_SWITCHES}"
  fi
}

apply_switches() {  # apply_switches "<switches>" <settings file under the repo>
  local on=" $1 " settings="$2"
  yes_no() { [[ "$on" == *" $1 "* ]] && echo "$2" || echo "$3"; }
  mkdir -p "$(dirname "$settings")"
  printf 'looks:\n  enabled: %s\nlock:\n  enabled: %s\n' "$(yes_no clip true false)" "$(yes_no lock true false)" > "$settings"
  export EVD_CONFIG="$settings"  # relative to the repo: the same path inside the container (/work)
  export EVD_OVERLAY="suspect=$(yes_no suspect 1 0),idle=$(yes_no idle 1 0),lightbar=$(yes_no lightbar 1 0)"
}
