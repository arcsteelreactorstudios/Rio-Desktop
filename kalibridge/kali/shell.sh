# Loaded by every KaliBridge terminal session, in bash and zsh alike.
#
# The shell reports to the server through invisible terminal escape sequences:
#   ESC ] 7770 ; <nonce> ; S ; <shell pid> BEL          session is ready
#   ESC ] 7770 ; <nonce> ; C ; <command id> BEL         command output starts here
#   ESC ] 7770 ; <nonce> ; D ; <id> ; <exit> ; <cwd in base64> BEL   prompt is back
# The nonce is random per session, so command output cannot forge them by accident.

__kb_nonce=$KALIBRIDGE_NONCE
unset KALIBRIDGE_NONCE
__kb_id=

# The user's own shell configuration first (it lives on the /root volume), ours on top.
if [ -n "${ZSH_VERSION:-}" ]; then
    [ -r ~/.zshrc ] && . ~/.zshrc
else
    [ -r ~/.bashrc ] && . ~/.bashrc
fi

__kb_mark() { printf '\033]7770;%s;%s\007' "$__kb_nonce" "$1"; }

# Typed by the server ahead of each command. Replaces the plumbing line on screen with the
# command itself, so that someone watching the dashboard sees a normal terminal.
__kb_begin() {
    __kb_id=$1
    printf '\033[1A\033[2K\r\033[1;36mai$\033[0m %s\n' "$(cat "/run/kalibridge/$KALIBRIDGE_SESSION_ID/$1.sh")"
    __kb_mark "C;$1"
}

__kb_prompt() {
    local code=$?
    __kb_mark "D;$__kb_id;$code;$(printf %s "$PWD" | base64 -w0)"
    __kb_id=
    return $code
}

if [ -n "${ZSH_VERSION:-}" ]; then
    setopt interactive_comments hist_ignore_space
    unsetopt prompt_sp
    # Ahead of the user's own hook: whatever that prints belongs to the prompt, not the output.
    functions[__kb_user_precmd]=${functions[precmd]:-:}
    precmd() { __kb_prompt; __kb_user_precmd; }
    PROMPT='%F{red}root@kali%f:%F{blue}%~%f# '
else
    HISTCONTROL=ignorespace
    PROMPT_COMMAND=__kb_prompt
    PS1='\[\033[1;31m\]root@kali\[\033[0m\]:\[\033[1;34m\]\w\[\033[0m\]\$ '
fi

__kb_mark "S;$$"
