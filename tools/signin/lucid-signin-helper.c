/*
 * lucid-signin-helper — checks a Lucid Sign-in PIN or face for one person.
 *
 * Installed setuid root (like unix_chkpwd) so the lock screen, which runs as you,
 * can check your PIN and face. A non-root caller can only check their OWN account.
 *
 *   lucid-signin-helper pin USER PLACE        PIN on stdin   -> 0 ok (saved password on stdout)
 *   lucid-signin-helper face USER PLACE                      -> 0 ok (saved password on stdout)
 *   lucid-signin-helper remember USER         password on stdin; keeps it sealed by the security chip
 *   lucid-signin-helper methods USER PLACE                   -> prints "pin" and/or "face"
 *
 * Exit: 0 ok, 1 no match, 2 not set up / not allowed here / waiting after wrong tries, 3 error.
 * PLACE: signin | lock | admin
 */
#define _GNU_SOURCE
#include <crypt.h>
#include <errno.h>
#include <fcntl.h>
#include <pwd.h>
#include <shadow.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define DIR "/var/lib/lucid/signin"
#define FACE "/usr/lib/lucid/face.py"
#define CREDS "/usr/bin/systemd-creds"
#define MAXIN 512

static char conf_pinhash[256];
static int conf_pin, conf_face, conf_face_ir;
static char conf_places[128];

static int valid_user(const char *u) {
    size_t n = strlen(u);
    if (n == 0 || n > 32) return 0;
    for (size_t i = 0; i < n; i++) {
        char c = u[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.'))
            return 0;
    }
    return u[0] != '.' && u[0] != '-';
}

static int valid_place(const char *p) {
    return !strcmp(p, "signin") || !strcmp(p, "lock") || !strcmp(p, "admin");
}

static void path_for(char *out, size_t n, const char *user, const char *file) {
    snprintf(out, n, DIR "/%s/%s", user, file);
}

static void load_conf(const char *user) {
    char p[256], line[512];
    conf_pin = conf_face = 0;
    conf_pinhash[0] = 0;
    strcpy(conf_places, "signin,lock,admin");
    path_for(p, sizeof p, user, "conf");
    FILE *f = fopen(p, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\n")] = 0;
        if (!strncmp(line, "pinhash=", 8)) snprintf(conf_pinhash, sizeof conf_pinhash, "%s", line + 8);
        else if (!strncmp(line, "face=", 5)) conf_face = atoi(line + 5) == 1;
        else if (!strncmp(line, "places=", 7)) snprintf(conf_places, sizeof conf_places, "%s", line + 7);
    }
    fclose(f);
    conf_pin = conf_pinhash[0] == '$';
    char fp[256];
    path_for(fp, sizeof fp, user, "face.npy");
    if (access(fp, R_OK) != 0) conf_face = 0;
    conf_face_ir = 0;
    path_for(fp, sizeof fp, user, "face.json");
    FILE *j = fopen(fp, "r");
    if (j) {
        char buf[512];
        size_t n = fread(buf, 1, sizeof buf - 1, j);
        buf[n] = 0;
        fclose(j);
        conf_face_ir = strstr(buf, "\"ir\": true") != NULL;
    }
}

static int place_on(const char *place) {
    char buf[130];
    snprintf(buf, sizeof buf, ",%s,", conf_places);
    char want[20];
    snprintf(want, sizeof want, ",%s,", place);
    return strstr(buf, want) != NULL;
}

static int read_stdin(char *buf, size_t n) {
    size_t got = 0;
    ssize_t r;
    while (got < n - 1 && (r = read(0, buf + got, n - 1 - got)) > 0) got += r;
    buf[got] = 0;
    buf[strcspn(buf, "\n")] = 0;
    return (int)got;
}

/* ---- wrong-try waits: 5 wrong -> 30 s, then doubling up to 10 min; 15 wrong -> PIN off until the password is used ---- */
static void fails_get(const char *user, int *count, long *until) {
    char p[256];
    *count = 0; *until = 0;
    path_for(p, sizeof p, user, "fails");
    FILE *f = fopen(p, "r");
    if (!f) return;
    if (fscanf(f, "%d %ld", count, until) != 2) { *count = 0; *until = 0; }
    fclose(f);
}

static void fails_set(const char *user, int count, long until) {
    char p[256];
    path_for(p, sizeof p, user, "fails");
    if (count == 0) { unlink(p); return; }
    int fd = open(p, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, 0600);
    if (fd < 0) return;
    dprintf(fd, "%d %ld\n", count, until);
    close(fd);
}

static int locked_out(const char *user) {
    int c; long until;
    fails_get(user, &c, &until);
    if (c >= 15) return 1;
    return time(NULL) < until;
}

static void wrong_try(const char *user) {
    int c; long until;
    fails_get(user, &c, &until);
    c++;
    long wait = 0;
    if (c >= 5) {
        wait = 30L << (c - 5 > 5 ? 5 : c - 5);
        if (wait > 600) wait = 600;
    }
    fails_set(user, c, wait ? time(NULL) + wait : 0);
}

static volatile sig_atomic_t timed_out;
static void on_alarm(int s) { (void)s; timed_out = 1; }

/* ---- run a program as root with a clean environment, capture stdout ---- */
static int run(char *const argv[], const char *in, char *out, size_t outn, int timeout_s) {
    int pin[2], pout[2];
    if (pipe(pin) || pipe(pout)) return -1;
    pid_t pid = fork();
    if (pid < 0) return -1;
    if (pid == 0) {
        dup2(pin[0], 0); dup2(pout[1], 1);
        int dn = open("/dev/null", O_WRONLY);
        if (dn >= 0) dup2(dn, 2);
        close(pin[1]); close(pout[0]);
        char *env[] = {"PATH=/usr/sbin:/usr/bin:/sbin:/bin", "LANG=C.UTF-8", "HOME=/root", NULL};
        execve(argv[0], argv, env);
        _exit(127);
    }
    close(pin[0]); close(pout[1]);
    if (in) { ssize_t w = write(pin[1], in, strlen(in)); (void)w; }
    close(pin[1]);
    size_t got = 0;
    ssize_t r;
    timed_out = 0;
    alarm(timeout_s);
    while (out && got < outn - 1 && (r = read(pout[0], out + got, outn - 1 - got)) > 0) got += r;
    if (out) out[got] = 0;
    close(pout[0]);
    int st = 0;
    while (waitpid(pid, &st, 0) < 0) {
        if (errno != EINTR) break;
        if (timed_out) { kill(pid, SIGKILL); }
    }
    alarm(0);
    if (timed_out) return -1;
    return WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}



/* the real password, sealed by the security chip (TPM) when the computer has one */
static void print_secret(const char *user) {
    char p[256], name[64], out[MAXIN];
    path_for(p, sizeof p, user, "password.cred");
    if (access(p, R_OK) != 0) return;
    snprintf(name, sizeof name, "lucid-signin-%s", user);
    char *argv[] = {CREDS, "decrypt", "--name", name, p, "-", NULL};
    if (run(argv, NULL, out, sizeof out, 20) == 0) {
        out[strcspn(out, "\n")] = 0;
        fputs(out, stdout);
    }
    memset(out, 0, sizeof out);
}

static int password_ok(const char *user, const char *pw) {
    struct spwd *sp = getspnam(user);
    if (!sp || !sp->sp_pwdp || sp->sp_pwdp[0] == '!' || sp->sp_pwdp[0] == '*' || !sp->sp_pwdp[0]) return 0;
    struct crypt_data cd;
    memset(&cd, 0, sizeof cd);
    char *h = crypt_r(pw, sp->sp_pwdp, &cd);
    return h && strcmp(h, sp->sp_pwdp) == 0;
}

int main(int argc, char **argv) {
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_alarm;
    sigaction(SIGALRM, &sa, NULL);
    umask(077);
    if (argc < 3) return 3;
    const char *cmd = argv[1], *user = argv[2];
    if (!valid_user(user) || !getpwnam(user)) return 3;
    uid_t caller = getuid();
    if (caller != 0) {
        struct passwd *pw = getpwuid(caller);
        if (!pw || strcmp(pw->pw_name, user) != 0) return 3;   /* only your own account */
    }
    if (setuid(0) != 0 || setgid(0) != 0) return 3;
    load_conf(user);

    if (!strcmp(cmd, "methods") && argc >= 4 && valid_place(argv[3])) {
        if (place_on(argv[3])) {
            /* the normal camera never approves admin prompts; it asks you to turn your head elsewhere */
            if (conf_face && conf_face_ir) puts("face");
            else if (conf_face && strcmp(argv[3], "admin") != 0) puts("faceturn");
            if (conf_pin) puts(locked_out(user) ? "pinwait" : "pin");
        }
        return 0;
    }
    if (!strcmp(cmd, "pin") && argc >= 4 && valid_place(argv[3])) {
        char pin[MAXIN];
        read_stdin(pin, sizeof pin);
        if (!conf_pin || !place_on(argv[3])) return 2;
        size_t n = strlen(pin);
        int digits = n >= 4 && n <= 8;
        for (size_t i = 0; i < n && digits; i++) if (pin[i] < '0' || pin[i] > '9') digits = 0;
        if (!digits) { memset(pin, 0, sizeof pin); return 1; }        /* not a PIN: let the password check run */
        if (locked_out(user)) { memset(pin, 0, sizeof pin); return 2; }
        struct crypt_data cd;
        memset(&cd, 0, sizeof cd);
        char *h = crypt_r(pin, conf_pinhash, &cd);
        memset(pin, 0, sizeof pin);
        if (h && strcmp(h, conf_pinhash) == 0) {
            fails_set(user, 0, 0);
            print_secret(user);
            return 0;
        }
        wrong_try(user);
        return 1;
    }
    if (!strcmp(cmd, "face") && argc >= 4 && valid_place(argv[3])) {
        if (!conf_face || !place_on(argv[3])) return 2;
        char out[64];
        if (!conf_face_ir && !strcmp(argv[3], "admin")) return 2;
        char *a[] = {"/usr/bin/python3", "-I", FACE, "check", (char *)user, argv[3], NULL};
        if (run(a, NULL, out, sizeof out, 14) == 0) {
            print_secret(user);
            return 0;
        }
        return 1;
    }
    if (!strcmp(cmd, "remember")) {
        char pw[MAXIN];
        read_stdin(pw, sizeof pw);
        if (!conf_pin && !conf_face) { memset(pw, 0, sizeof pw); return 2; }
        if (!password_ok(user, pw)) { memset(pw, 0, sizeof pw); return 1; }
        fails_set(user, 0, 0);       /* the real password clears wrong-PIN waits */
        char p[256], tmp[300], name[64], cur[MAXIN];
        path_for(p, sizeof p, user, "password.cred");
        /* already sealed and the same? nothing to do */
        cur[0] = 0;
        if (access(p, R_OK) == 0) {
            snprintf(name, sizeof name, "lucid-signin-%s", user);
            char *d[] = {CREDS, "decrypt", "--name", name, p, "-", NULL};
            if (run(d, NULL, cur, sizeof cur, 20) == 0) cur[strcspn(cur, "\n")] = 0;
            if (!strcmp(cur, pw)) { memset(pw, 0, sizeof pw); memset(cur, 0, sizeof cur); return 0; }
        }
        memset(cur, 0, sizeof cur);
        snprintf(tmp, sizeof tmp, "%s.new", p);
        snprintf(name, sizeof name, "lucid-signin-%s", user);
        char *e[] = {CREDS, "encrypt", "--with-key=auto", "--name", name, "-", tmp, NULL};
        int rc = run(e, pw, NULL, 0, 30);
        memset(pw, 0, sizeof pw);
        if (rc == 0 && rename(tmp, p) == 0) return 0;
        unlink(tmp);
        return 3;
    }
    return 3;
}
