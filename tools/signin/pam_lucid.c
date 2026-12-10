/*
 * pam_lucid — Lucid Sign-in: face and PIN for the sign-in screen, lock screen and admin prompts.
 *
 *   auth  [success=N default=ignore]  pam_lucid.so          face, then "PIN or password"
 *   auth  optional                    pam_lucid.so remember after the password worked: keep it sealed
 *
 * When the face or PIN matches, the module swaps in your real password (kept sealed by the
 * security chip) so your saved passwords unlock like they do with the password.
 * Any problem here returns "ignore", so the normal password always still works.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <security/pam_ext.h>
#include <security/pam_modules.h>

#define HELPER "/usr/lib/lucid/lucid-signin-helper"
#define MAXOUT 512

static const char *place_for(const char *svc) {
    if (!svc) return NULL;
    if (!strcmp(svc, "lightdm")) return "signin";
    if (!strcmp(svc, "cinnamon-screensaver")) return "lock";
    if (!strcmp(svc, "sudo") || !strcmp(svc, "sudo-i") || !strcmp(svc, "polkit-1")) return "admin";
    return NULL;
}

/* run the helper; returns its exit code (or -1), fills out with its stdout */
static int helper(const char *cmd, const char *user, const char *place, const char *in, char *out, size_t outn) {
    int pin[2], pout[2];
    if (out && outn) out[0] = 0;
    if (pipe2(pin, O_CLOEXEC) || pipe2(pout, O_CLOEXEC)) return -1;
    struct sigaction ign, old;
    memset(&ign, 0, sizeof ign);
    ign.sa_handler = SIG_DFL;
    sigaction(SIGCHLD, &ign, &old);
    pid_t pid = fork();
    if (pid < 0) { sigaction(SIGCHLD, &old, NULL); return -1; }
    if (pid == 0) {
        dup2(pin[0], 0); dup2(pout[1], 1);
        int dn = open("/dev/null", O_WRONLY);
        if (dn >= 0) dup2(dn, 2);
        char *argv[] = {HELPER, (char *)cmd, (char *)user, (char *)(place ? place : ""), NULL};
        if (!place) argv[3] = NULL;
        char *env[] = {"PATH=/usr/bin:/bin", NULL};
        execve(HELPER, argv, env);
        _exit(127);
    }
    close(pin[0]); close(pout[1]);
    if (in) { ssize_t w = write(pin[1], in, strlen(in)); (void)w; }
    close(pin[1]);
    size_t got = 0;
    ssize_t r;
    while (out && got < outn - 1 && ((r = read(pout[0], out + got, outn - 1 - got)) > 0 || (r < 0 && errno == EINTR)))
        if (r > 0) got += r;
    if (out) out[got] = 0;
    close(pout[0]);
    int st = 0;
    while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    sigaction(SIGCHLD, &old, NULL);
    return WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}

static void wipe(char *s, size_t n) { if (s) { volatile char *p = s; while (n--) *p++ = 0; } }

static int use_secret(pam_handle_t *pamh, char *secret) {
    if (secret[0]) pam_set_item(pamh, PAM_AUTHTOK, secret);
    wipe(secret, MAXOUT);
    return PAM_SUCCESS;
}

PAM_EXTERN int pam_sm_authenticate(pam_handle_t *pamh, int flags, int argc, const char **argv) {
    (void)flags;
    const char *user = NULL, *svc = NULL, *rhost = NULL;
    if (access(HELPER, X_OK) != 0) return PAM_IGNORE;
    if (pam_get_user(pamh, &user, NULL) != PAM_SUCCESS || !user || !*user) return PAM_IGNORE;
    pam_get_item(pamh, PAM_SERVICE, (const void **)&svc);
    pam_get_item(pamh, PAM_RHOST, (const void **)&rhost);
    if (rhost && *rhost && strcmp(rhost, "localhost")) return PAM_IGNORE;   /* never for remote sign-ins */

    int remember = argc > 0 && !strcmp(argv[0], "remember");
    if (remember) {
        const void *tok = NULL;
        if (pam_get_item(pamh, PAM_AUTHTOK, &tok) == PAM_SUCCESS && tok && *(const char *)tok)
            helper("remember", user, NULL, (const char *)tok, NULL, 0);
        return PAM_IGNORE;
    }

    const char *place = place_for(svc);
    if (!place) return PAM_IGNORE;
    char methods[64];
    if (helper("methods", user, place, NULL, methods, sizeof methods) != 0) return PAM_IGNORE;
    int face_turn = strstr(methods, "faceturn") != NULL;
    int has_face = strstr(methods, "face") != NULL, has_pin = strstr(methods, "pin\n") != NULL;
    int pin_wait = strstr(methods, "pinwait") != NULL;
    if (!has_face && !has_pin && !pin_wait) return PAM_IGNORE;

    char secret[MAXOUT];
    if (has_face) {
        pam_info(pamh, face_turn ? "Look at the camera, then turn your head a little…" : "Looking for your face…");
        if (helper("face", user, place, NULL, secret, sizeof secret) == 0)
            return use_secret(pamh, secret);
        wipe(secret, sizeof secret);
    }
    if (pin_wait) pam_info(pamh, "Too many wrong PINs. Use your password, or wait a bit and try your PIN again.");
    if (!has_pin) return PAM_IGNORE;          /* the normal password prompt comes next */

    const char *tok = NULL;
    int rc = pam_get_authtok(pamh, PAM_AUTHTOK, &tok, "PIN or password: ");
    if (rc != PAM_SUCCESS || !tok) return rc == PAM_CONV_AGAIN ? PAM_INCOMPLETE : PAM_IGNORE;
    rc = helper("pin", user, place, tok, secret, sizeof secret);
    if (rc == 0) return use_secret(pamh, secret);
    wipe(secret, sizeof secret);
    return PAM_IGNORE;                          /* not the PIN: the password check uses what was typed */
}

PAM_EXTERN int pam_sm_setcred(pam_handle_t *pamh, int flags, int argc, const char **argv) {
    (void)pamh; (void)flags; (void)argc; (void)argv;
    return PAM_IGNORE;
}
