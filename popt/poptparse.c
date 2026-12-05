/** \ingroup popt
 * @file
 */

/* (C) 1998-2002 Red Hat, Inc. -- Licensing details are in the COPYING
   file accompanying popt source distributions, available from 
   ftp://ftp.rpm.org/pub/rpm/dist. */

#include "system.h"

#define POPT_ARGV_ARRAY_GROW_DELTA 5

int poptDupArgv(int argc, const char **argv,
		int * argcPtr, const char *** argvPtr)
{
    size_t nb, argv_bytes;
    const char ** argv2;
    char * dst;
    int i;

    if (argc <= 0 || argv == NULL)	/* XXX can't happen */
	return POPT_ERROR_NOARG;
    if ((size_t)argc >= SIZE_MAX / sizeof(*argv))
	return POPT_ERROR_OVERFLOW;
    nb = argv_bytes = ((size_t)argc + 1) * sizeof(*argv);
    for (i = 0; i < argc; i++) {
	size_t len;

	if (argv[i] == NULL)
	    return POPT_ERROR_NOARG;
	len = strlen(argv[i]);
	if (len >= SIZE_MAX - nb)
	    return POPT_ERROR_OVERFLOW;
	nb += len + 1;
    }
	
    dst = malloc(nb);
    if (dst == NULL)			/* XXX can't happen */
	return POPT_ERROR_MALLOC;
    argv2 = (void *) dst;
    dst += argv_bytes;

    for (i = 0; i < argc; i++) {
	size_t len = strlen(argv[i]) + 1;
	argv2[i] = dst;
	memcpy(dst, argv[i], len);
	dst += len;
    }
    argv2[argc] = NULL;

    if (argvPtr) {
	*argvPtr = argv2;
    } else {
	free(argv2);
	argv2 = NULL;
    }
    if (argcPtr)
	*argcPtr = argc;
    return 0;
}

int poptParseArgvString(const char * s, int * argcPtr, const char *** argvPtr)
{
    const char * src;
    char quote = '\0';
    int argvAlloced = POPT_ARGV_ARRAY_GROW_DELTA;
    const char ** argv = malloc(sizeof(*argv) * argvAlloced);
    const char ** argv_tmp;
    int argc = 0;
    size_t buflen = strlen(s) + 1;
    char * buf, * bufOrig = NULL;
    int rc = POPT_ERROR_MALLOC;

    if (argv == NULL) return rc;
    buf = bufOrig = calloc((size_t)1, buflen);
    if (buf == NULL) {
	free(argv);
	return rc;
    }
    argv[argc] = buf;

    for (src = s; *src != '\0'; src++) {
	if (quote == *src) {
	    quote = '\0';
	} else if (quote != '\0') {
	    if (*src == '\\') {
		src++;
		if (!*src) {
		    rc = POPT_ERROR_BADQUOTE;
		    goto exit;
		}
		if (*src != quote) *buf++ = '\\';
	    }
	    *buf++ = *src;
	} else if (_isspaceptr(src)) {
	    if (*argv[argc] != '\0') {
		buf++, argc++;
		if (argc == argvAlloced) {
		    argvAlloced += POPT_ARGV_ARRAY_GROW_DELTA;
		    argv_tmp = realloc(argv, sizeof(*argv) * argvAlloced);
		    if (argv_tmp == NULL) goto exit;
		    argv = argv_tmp;
		}
		argv[argc] = buf;
	    }
	} else switch (*src) {
	  case '"':
	  case '\'':
	    quote = *src;
	    break;
	  case '\\':
	    src++;
	    if (!*src) {
		rc = POPT_ERROR_BADQUOTE;
		goto exit;
	    }
	    /* fallthrough */
	  default:
	    *buf++ = *src;
	    break;
	}
    }

    if (strlen(argv[argc])) {
	argc++, buf++;
    }

    rc = poptDupArgv(argc, argv, argcPtr, argvPtr);

exit:
    if (bufOrig) free(bufOrig);
    if (argv) free(argv);
    return rc;
}

/* still in the dev stage.
 * return values, perhaps 1== file error
 * 2== line to long
 * 3== umm.... more?
 */
int poptConfigFileToString(FILE *fp, char ** argstrp,
		UNUSED(int flags))
{
    char line[999];
    char * argstr;
    size_t used = 0;
    size_t maxargvlen = 480;

    *argstrp = NULL;
    if (fp == NULL)
	return POPT_ERROR_NULLARG;

    argstr = calloc(maxargvlen, sizeof(*argstr));
    if (argstr == NULL) return POPT_ERROR_MALLOC;

    while (fgets(line, (int)sizeof(line), fp) != NULL) {
	char *p = line, *q, *dst;
	const char *value = NULL;
	size_t linelen, namelen, valuelen, added, needed;

	while (*p != '\0' && _isspaceptr(p))
	    p++;

	linelen = strlen(p);
	if (linelen >= sizeof(line)-1) {
	    free(argstr);
	    return POPT_ERROR_OVERFLOW;
	}
	if (*p == '\0' || *p == '\n' || *p == '#')
	    continue;

	for (q = p; *q && !_isspaceptr(q) && *q != '='; q++) {}
	if (_isspaceptr(q)) {
	    *q++ = '\0';
	    while (*q && _isspaceptr(q))
		q++;
	}
	if (*q) {
	    char *end = p + linelen;
	    if (*q != '=')
		continue;
	    *q++ = '\0';
	    while (*q && _isspaceptr(q))
		q++;
	    if (!*q)
		continue;
	    while (_isspaceptr(--end))
		*end = '\0';
	    value = q;
	}

	namelen = strlen(p);
	valuelen = value ? strlen(value) : 0;
	added = sizeof(" --") - 1 + namelen + (value ? 3 + valuelen : 0);
	if (added >= SIZE_MAX - used) {
	    free(argstr);
	    return POPT_ERROR_OVERFLOW;
	}
	needed = used + added + 1;
	if (needed > maxargvlen) {
	    char *resized;
	    maxargvlen = maxargvlen <= SIZE_MAX / 2 ? maxargvlen * 2 : needed;
	    if (maxargvlen < needed)
		maxargvlen = needed;
	    resized = realloc(argstr, maxargvlen);
	    if (resized == NULL) {
		free(argstr);
		return POPT_ERROR_MALLOC;
	    }
	    argstr = resized;
	}

	dst = argstr + used;
	memcpy(dst, " --", sizeof(" --") - 1);
	dst += sizeof(" --") - 1;
	memcpy(dst, p, namelen);
	dst += namelen;
	if (value) {
	    *dst++ = '=';
	    *dst++ = '"';
	    memcpy(dst, value, valuelen);
	    dst += valuelen;
	    *dst++ = '"';
	}
	*dst = '\0';
	used += added;
    }

    *argstrp = argstr;
    return 0;
}
