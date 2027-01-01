# bashcam recorder. Bash sources this file (through BASH_ENV) just before it runs
# the recorded script. It installs a DEBUG trap that writes one record per command.
#
# Rules for this file: never fork, never read stdin, never leave a trace in $?, $_
# or PIPESTATUS, and never use =~ (it would clobber the script's BASH_REMATCH).

unset BASH_ENV
if [[ -n ${BASHCAM_ORIG_BASH_ENV-} ]]; then
  export BASH_ENV=$BASHCAM_ORIG_BASH_ENV
  # shellcheck disable=SC1090
  [[ -r $BASH_ENV ]] && . "$BASH_ENV"
fi

__bc_dir=$BASHCAM_DIR
__bc_token=$BASHCAM_TOKEN
__bc_max=$BASHCAM_MAX_STEPS
unset BASHCAM_DIR BASHCAM_TOKEN BASHCAM_MAX_STEPS BASHCAM_ORIG_BASH_ENV

__bc_pid=$BASHPID
__bc_id=main
__bc_seq=0
__bc_last=
# Private copies of the terminal streams. Step markers go here, so they land in the
# right place even while the script redirects its own output somewhere else.
exec {__bc_out}>&1 {__bc_err}>&2 {__bc_fd}>>"$__bc_dir/main.trace"

# Record layout: RS token US field US field ... US GS declare-output
__bashcam_hook() {
  local __bc_t0=$EPOCHREALTIME
  if [[ $- == *x* ]]; then
    { local -; set +x; } 2>/dev/null
  fi
  __bc_last=$4
  if [[ $BASHPID != "$__bc_pid" ]]; then
    # First command inside a new subshell: give it its own trace file.
    local __bc_parent=$__bc_id:$__bc_seq
    __bc_pid=$BASHPID
    __bc_id=$BASHPID-${EPOCHREALTIME//[!0-9]/}
    __bc_seq=0
    exec {__bc_fd}>>"$__bc_dir/$__bc_id.trace"
    builtin printf '%s\n' "$__bc_parent" >&"$__bc_fd"
  fi
  if ((__bc_seq >= __bc_max)); then
    builtin printf '\036%s\037TRUNCATED\037' "$__bc_token" >&"$__bc_fd"
    trap - DEBUG
    return 0
  fi
  __bc_seq=$((__bc_seq + 1))
  {
    builtin printf '\036%s' "$__bc_token"
    builtin printf '\037%s' "$__bc_seq" "$__bc_t0" "${#FUNCNAME[@]}" \
      "${FUNCNAME[1]-}" "${BASH_SOURCE[1]-}" "$@"
    builtin printf '\037\035'
    builtin declare -p
    # The clock is read last so that recording time is not billed to the command.
    builtin printf '\035%s' "$EPOCHREALTIME"
  } >&"$__bc_fd"
  builtin printf '\036%s:%s:%s\036' "$__bc_token" "$__bc_id" "$__bc_seq" >&"$__bc_out"
  builtin printf '\036%s:%s:%s\036' "$__bc_token" "$__bc_id" "$__bc_seq" >&"$__bc_err"
  return 0
} 2>/dev/null

builtin declare -p >"$__bc_dir/baseline"
set -o functrace
# Everything volatile ($?, $_, PIPESTATUS) must be expanded by the very first command.
# The second command puts $_ back; Bash itself restores $? and PIPESTATUS.
trap '__bashcam_hook "$?" "$LINENO" "$BASH_COMMAND" "$_" "${#PIPESTATUS[@]}" "${PIPESTATUS[@]}" "$@"; : "$__bc_last"' DEBUG
