/* Optional C builds of the hottest engine loops (the development notes, the development notes).
 *
 * Built by tools/build_cext.py into crsim/_cext/_speedups.<tag>.pyd (or .so), which
 * git ignores. crsim/_cext/__init__.py loads it only when its ABI_VERSION matches and
 * its SOURCE_SHA256 equals the hash of this file as it is now, so a module compiled
 * from an older copy of this file is refused and the pure-Python loops run instead.
 * Both functions give exactly the answers of the Python code they replace
 * (src/crsim/tests/test_cext.py runs them side by side); any change to that Python
 * code must be mirrored here and ABI_VERSION bumped, or the pin in test_cext fails.
 *
 * route_search(width, height, costs_or_None, lookup_or_None, start, goal, method,
 *              weight, accumulated_heuristic, refresh, reopen, budget)
 *   -> (goal_first_nodes_list, [new, refreshed, reopened, peak], remaining)
 *   crsim.route_search._Run.run: neighbours in NEIGHBOURS order (up, down, left,
 *   right, upper-left, lower-left, lower-right, upper-right); a node enters the heap
 *   with a strict-improvement sift up; removal moves the last node to the root and
 *   sifts it down testing the right child before the left, moving only on a strict
 *   improvement; the start is expanded before it is closed; a popped node is closed,
 *   expanded, then the budget and goal tests run. All sums wrap to signed 32 bits as
 *   Java int arithmetic does. Heuristic method 3 (Euclidean, non-accumulated) is not
 *   handled; the caller keeps Python for it.
 *
 * spatial_query(columns, entities, x_first, x_last, y_first, y_last, qx, qy, radius,
 *               type_mask, exclude_team) -> list, or None
 *   The bucket walk of crsim.entity.SpatialIndex.query (circle queries): per bucket
 *   column x_first..x_last, the occupied (cy, slots) pairs in ascending cy, each slot
 *   once (first sighting), filtered by the type mask, the excluded team and the
 *   strict circle test. Returns None, before touching anything, whenever an input
 *   falls outside the range where 64-bit arithmetic is exact; the caller then runs
 *   the Python loop.
 *
 * ABI 2 (the development notes part 2), each described at its definition:
 *   target_validate, target_scan, reference_in_range, default_target_xpos (crsim.targeting:
 *   the validator, the candidate selector's loop, the reference range test, the
 *   x-position default target); index_rebuild, index_columns, index_views
 *   (crsim.entity.SpatialIndex.rebuild / _build_columns, SelectionChain.candidates).
 *   Each answers a "fall back" value (None / NotImplemented / False) before deciding
 *   when an input is outside what it handles, and the Python code runs. Attribute
 *   reads go through ga(), which caches __slots__ offsets per type version.
 * ABI 3: movement_setup and movement_visit (Battle._movement_visit), in their section.
 * ABI 4: targeting_setup and targeting_visit (Battle._targeting_visit), likewise.
 * ABI 5: index_rebuild keeps boxes instead of filling buckets (SpatialIndex._boxes);
 *   box_query walks them. overlay_build, zero_list, units_tick, units_settled: the rest of
 *   Battle.step for an ordinary board (step section). slot_offset, take_slots, fill_object
 *   and fill_attributes: battle_snapshot's object states.
 * ABI 6: units_tick takes the evolution runtime and visits evolved bodies between its hooks;
 *   units_having.
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>

#if PY_VERSION_HEX < 0x030D0000      /* 3.12: the same functions under their older names */
#define PyCFunctionFast _PyCFunctionFast
#define PyObject_GetOptionalAttr _PyObject_LookupAttr
#endif
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "speedups_hash.h" /* CRSIM_SOURCE_SHA256, written by tools/build_cext.py */

#define ABI_VERSION 6

#define UNPRICED ((int64_t)-2147483648LL)
#define UNVISITED 0
#define OPEN 1
#define CLOSED 2

#define INT_MAX32 0x7FFFFFFFLL
#define GUARD_LIMIT 46340LL
#define SATURATED_DISTANCE 65535LL
#define NEUTRAL_SIDE 100LL
/* Inputs of spatial_query are accepted only inside +-2^30, so every product fits. */
#define SAFE_LIMIT (1LL << 30)

static const int NB_DC[8] = {0, 0, -1, 1, -1, -1, 1, 1};
static const int NB_DR[8] = {-1, 1, 0, 0, -1, 1, 1, -1};
static const int NB_F[8] = {10, 10, 10, 10, 14, 14, 14, 14};

/* Wraps to a signed 32-bit value; unsigned arithmetic, so no overflow is undefined. */
static inline int32_t w32(uint64_t v) { return (int32_t)(uint32_t)v; }

static PyObject *route_search(PyObject *self, PyObject *args)
{
    long width, height, start, goal, method, budget;
    long long weight;
    int acc, refresh, reopen;
    PyObject *costs_obj, *lookup;
    if (!PyArg_ParseTuple(args, "llOOlllLpppl", &width, &height, &costs_obj, &lookup, &start,
                          &goal, &method, &weight, &acc, &refresh, &reopen, &budget))
        return NULL;
    if (lookup == Py_None)
        lookup = NULL;
    if (!acc && method != 0 && method != 1 && method != 2) {
        PyErr_SetString(PyExc_ValueError, "C route search handles heuristic methods 0-2 only");
        return NULL;
    }
    if (width <= 0 || height <= 0 || width > 46340 || height > 46340) {
        PyErr_SetString(PyExc_ValueError, "map size out of range");
        return NULL;
    }
    long cells = width * height;
    if (start < 0 || start >= cells || goal < 0 || goal >= cells) {
        PyErr_Format(PyExc_ValueError, "start %ld or goal %ld is off the map", start, goal);
        return NULL;
    }
    int64_t *cost = (int64_t *)malloc(sizeof(int64_t) * cells);
    unsigned char *states = (unsigned char *)calloc(cells, 1);
    int32_t *parents = (int32_t *)calloc(cells, sizeof(int32_t));
    int32_t *carried = (int32_t *)calloc(cells, sizeof(int32_t));
    int32_t *priority = (int32_t *)calloc(cells, sizeof(int32_t));
    int32_t *nodes = (int32_t *)malloc(sizeof(int32_t) * (cells + 16));
    PyObject *result = NULL;
    if (!cost || !states || !parents || !carried || !priority || !nodes) {
        PyErr_NoMemory();
        goto done;
    }
    if (costs_obj == Py_None) {
        for (long i = 0; i < cells; i++)
            cost[i] = UNPRICED;
    } else {
        PyObject *fast = PySequence_Fast(costs_obj, "costs must be a sequence");
        if (!fast)
            goto done;
        if (PySequence_Fast_GET_SIZE(fast) != cells) {
            Py_DECREF(fast);
            PyErr_SetString(PyExc_ValueError, "cost array does not match the map");
            goto done;
        }
        for (long i = 0; i < cells; i++) {
            cost[i] = PyLong_AsLongLong(PySequence_Fast_GET_ITEM(fast, i));
            if (cost[i] == -1 && PyErr_Occurred()) {
                Py_DECREF(fast);
                goto done;
            }
        }
        Py_DECREF(fast);
    }
    parents[start] = -1;
    parents[goal] = -1;
    int octile = !acc && (method == 1 || method == 2);
    long goal_col = goal % width, goal_row = goal / width;
    long size = 0, remaining = budget;
    long new_nodes = 0, refreshed = 0, reopened = 0, peak = 0;
    long node = start;
    int expanding_start = 1, start_only = 0;
    for (;;) {
        long col = node % width, row = node / width;
        int32_t carried_node = carried[node];
        for (int k = 0; k < 8; k++) {
            long nc = col + NB_DC[k], nr = row + NB_DR[k];
            if (nc < 0 || nc >= width || nr < 0 || nr >= height)
                continue;
            long target = nr * width + nc;
            int64_t c = cost[target];
            if (c == UNPRICED && lookup) {
                PyObject *r = PyObject_CallFunction(lookup, "ll", nc, nr);
                if (!r)
                    goto done;
                c = PyLong_AsLongLong(r);
                Py_DECREF(r);
                if (c == -1 && PyErr_Occurred())
                    goto done;
                cost[target] = c;
            }
            if (c == -1)
                continue;
            int st = states[target];
            if (st == CLOSED && !reopen)
                continue;
            if (st == OPEN && !refresh)
                continue;
            int32_t accumulated =
                w32((uint64_t)(int64_t)carried_node + (uint64_t)c * (uint64_t)NB_F[k]);
            int64_t dx = goal_col - nc, dy = goal_row - nr;
            int64_t ax = dx >= 0 ? dx : -dx, ay = dy >= 0 ? dy : -dy, h;
            if (octile)
                h = ax >= ay ? 10 * ax + 4 * ay : 10 * ay + 4 * ax;
            else
                h = 10 * (ax >= ay ? ax : ay);
            int32_t estimate =
                w32((uint64_t)(int64_t)accumulated + (uint64_t)weight * (uint64_t)h);
            if (st != UNVISITED && estimate >= priority[target])
                continue;
            parents[target] = (int32_t)node;
            carried[target] = acc ? estimate : accumulated;
            priority[target] = estimate;
            long i;
            if (st == OPEN) {
                for (i = 0; i < size; i++)
                    if (nodes[i] == target)
                        break;
                if (i == size) {
                    PyErr_Format(PyExc_RuntimeError, "node %ld is not in the heap", target);
                    goto done;
                }
                refreshed++;
            } else {
                states[target] = OPEN;
                i = size++;
                if (st == CLOSED)
                    reopened++;
                else
                    new_nodes++;
                if (size > peak)
                    peak = size;
            }
            while (i > 0) {
                long parent = (i - 1) >> 1;
                int32_t pn = nodes[parent];
                if (estimate >= priority[pn])
                    break;
                nodes[i] = pn;
                i = parent;
            }
            nodes[i] = (int32_t)target;
        }
        if (expanding_start) {
            expanding_start = 0;
            states[start] = CLOSED;
            if (size == 0) {
                start_only = 1;
                break;
            }
        } else {
            if (remaining > 0) {
                remaining -= 1;
                if (remaining == 0)
                    break;
            }
            if (states[goal] == CLOSED)
                break;
        }
        if (size == 0)
            break;
        node = nodes[0];
        size -= 1;
        if (size > 0) {
            int32_t moving = nodes[size];
            int32_t mp = priority[moving];
            long i = 0;
            for (;;) {
                long best = i;
                int32_t bp = mp;
                long right = 2 * i + 2, left = right - 1;
                if (right < size && bp > priority[nodes[right]]) {
                    best = right;
                    bp = priority[nodes[right]];
                }
                if (left < size && bp > priority[nodes[left]])
                    best = left;
                if (best == i)
                    break;
                nodes[i] = nodes[best];
                i = best;
            }
            nodes[i] = moving;
        }
        states[node] = CLOSED;
    }
    PyObject *route = PyList_New(0);
    if (!route)
        goto done;
    if (start_only) {
        PyObject *v = PyLong_FromLong(start);
        if (!v || PyList_Append(route, v) < 0) {
            Py_XDECREF(v);
            Py_DECREF(route);
            goto done;
        }
        Py_DECREF(v);
    } else {
        long n = goal;
        while (parents[n] != -1) {
            PyObject *v = PyLong_FromLong(n);
            if (!v || PyList_Append(route, v) < 0) {
                Py_XDECREF(v);
                Py_DECREF(route);
                goto done;
            }
            Py_DECREF(v);
            n = parents[n];
            if (PyList_GET_SIZE(route) > cells) {
                Py_DECREF(route);
                PyErr_SetString(PyExc_RuntimeError, "route search produced a cycle of parents");
                goto done;
            }
        }
    }
    result = Py_BuildValue("(N[llll]l)", route, new_nodes, refreshed, reopened, peak, remaining);
done:
    free(cost);
    free(states);
    free(parents);
    free(carried);
    free(priority);
    free(nodes);
    return result;
}

static PyObject *STR_TYPE, *STR_SIDE, *STR_X, *STR_Y, *STR_RADIUS;

/* ------------------------------------------------------------------------------------
 * Attribute reads. Every engine object these loops read (GridEntity, TargetView,
 * TargetingState, TargetingConfig, AttackSequenceEntry, SpatialIndex is the exception)
 * keeps its fields in __slots__, whose member descriptors sit at a fixed offset in the
 * instance. ga(obj, name) answers exactly PyObject_GetAttr(obj, name); for a type with
 * the generic __getattribute__ whose attribute is such a slot (Py_T_OBJECT_EX member
 * descriptor, a data descriptor, so nothing shadows it), the offset is cached per
 * (name, type, type version tag) and the read is one load. Any change to the type
 * (a monkeypatched attribute) gives it a new version tag and the generic read again.
 * An attribute the type does not have (IN_DICT) is read from the instance's dict, and any
 * other that is no such slot (offset 0) is remembered as a generic read. The names
 * are interned at regular distances, so the hash mixes the address before it cuts it; two
 * names with one hash would evict each other at every visit, hence the SLOT_PROBES places.
 * ------------------------------------------------------------------------------------ */

#ifndef Py_T_OBJECT_EX
#include <structmember.h>
#define Py_T_OBJECT_EX T_OBJECT_EX
#endif
#ifndef Py_RELATIVE_OFFSET
#define Py_RELATIVE_OFFSET 0
#endif

typedef struct {
    PyObject *name;
    PyTypeObject *type;
    unsigned int version;
    Py_ssize_t offset;
} SlotEntry;

#define SLOT_CACHE_BITS 12
#define SLOT_CACHE_SIZE (1 << SLOT_CACHE_BITS)
#define SLOT_PROBES 4
#define IN_DICT (-1)
static SlotEntry SLOT_CACHE[SLOT_CACHE_SIZE];

/* ga by the shared cache; *used, when given, is the entry of a read it remembers. */
static PyObject *ga_shared(PyObject *obj, PyObject *name, SlotEntry *used)
{
    PyTypeObject *tp = Py_TYPE(obj);
    uint64_t mixed = (((uint64_t)(uintptr_t)name >> 4) + ((uint64_t)(uintptr_t)tp << 20)) *
                     0x9E3779B97F4A7C15ULL;
    size_t h = (size_t)(mixed >> (64 - SLOT_CACHE_BITS));
    SlotEntry *e = NULL;
    for (size_t probe = 0; probe < SLOT_PROBES; probe++) {
        SlotEntry *at = &SLOT_CACHE[h ^ probe];
        if (at->name != name || at->type != tp) {
            if (!at->name && !e)
                e = at;
            continue;
        }
        e = at;
        if (tp->tp_version_tag == 0 || at->version != tp->tp_version_tag)
            break;
        *used = *at;
        if (at->offset > 0) {
            PyObject *v = *(PyObject **)((char *)obj + at->offset);
            if (v)
                return Py_NewRef(v);
        } else if (at->offset == IN_DICT) {
            PyObject **dict = _PyObject_GetDictPtr(obj);
            if (dict && *dict) {
                PyObject *v = PyDict_GetItemWithError(*dict, name);
                if (v)
                    return Py_NewRef(v);
                if (PyErr_Occurred())
                    return NULL;
            }
        }
        return PyObject_GetAttr(obj, name); /* an unset slot: the AttributeError */
    }
    if (!e)
        e = &SLOT_CACHE[h];
    PyObject *v = PyObject_GetAttr(obj, name);
    if (!v || tp->tp_getattro != PyObject_GenericGetAttr || tp->tp_version_tag == 0)
        return v;
    unsigned int version = tp->tp_version_tag;
    /* The class attribute of a member descriptor is the descriptor itself. */
    PyObject *descr = PyObject_GetAttr((PyObject *)tp, name);
    if (!descr) {
        if (!PyErr_ExceptionMatches(PyExc_AttributeError)) {
            Py_DECREF(v);
            return NULL;
        }
        PyErr_Clear(); /* an instance attribute: no descriptor to look up */
    }
    e->name = NULL;
    if (tp->tp_version_tag == version) {
        e->name = name;
        e->type = tp;
        e->version = version;
        e->offset = descr ? 0 : IN_DICT;
    }
    if (descr && Py_IS_TYPE(descr, &PyMemberDescr_Type) && tp->tp_version_tag == version) {
        PyMemberDef *m = ((PyMemberDescrObject *)descr)->d_member;
        if (m->type == Py_T_OBJECT_EX && !(m->flags & Py_RELATIVE_OFFSET) && m->offset > 0 &&
            PyType_IsSubtype(tp, ((PyDescrObject *)descr)->d_type) &&
            *(PyObject **)((char *)obj + m->offset) == v)
            e->offset = m->offset;
    }
    Py_XDECREF(descr);
    return v;
}

/* Most reads see one type for ever, so each place in this file that reads an attribute
 * keeps its own copy of the entry (ga, get_ll, get_bits and get_truth are macros that pass
 * it): a hit is three compares and a load, and an int or a bool is read without touching
 * its reference count. */
static SlotEntry SITES[1024];
#define SITE (&SITES[__COUNTER__])

/* The attribute's value, borrowed, or NULL when the shared cache has to answer. */
static __inline PyObject *peek(const SlotEntry *site, PyObject *obj, PyObject *name)
{
    PyTypeObject *tp = Py_TYPE(obj);
    if (site->type != tp || site->name != name || site->version != tp->tp_version_tag)
        return NULL;
    if (site->offset > 0)
        return *(PyObject **)((char *)obj + site->offset);
    if (site->offset == IN_DICT) {
        PyObject **dict = _PyObject_GetDictPtr(obj);
        if (dict && *dict) {
            PyObject *v = PyDict_GetItemWithError(*dict, name);
            if (!v && PyErr_Occurred())
                PyErr_Clear(); /* the shared path raises it again */
            return v;
        }
    }
    return NULL;
}

static __inline PyObject *ga_at(SlotEntry *site, PyObject *obj, PyObject *name)
{
    PyObject *v = peek(site, obj, name);
    return v ? Py_NewRef(v) : ga_shared(obj, name, site);
}
#define ga(obj, name) ga_at(SITE, (obj), (name))

/* Readers answer 0 (read), 1 (fall back: not an int, out of range) or -1 (Python error). */
#define TRY(expr)              \
    do {                       \
        int _st = (expr);      \
        if (_st)               \
            return _st;        \
    } while (0)

static int as_ll(PyObject *v, long long *out)
{
    if (!PyLong_Check(v))
        return 1;
    int overflow = 0;
    long long value = PyLong_AsLongLongAndOverflow(v, &overflow);
    if (value == -1 && PyErr_Occurred())
        return -1;
    if (overflow || value > SAFE_LIMIT || value < -SAFE_LIMIT)
        return 1;
    *out = value;
    return 0;
}

static __inline int get_ll_at(SlotEntry *site, PyObject *obj, PyObject *name, long long *out)
{
    PyObject *v = peek(site, obj, name);
    if (v && PyLong_Check(v) && PyUnstable_Long_IsCompact((PyLongObject *)v)) {
        *out = PyUnstable_Long_CompactValue((PyLongObject *)v); /* one digit: below 2^30 */
        return 0;
    }
    if (!(v = ga_shared(obj, name, site)))
        return -1;
    int st = as_ll(v, out);
    Py_DECREF(v);
    return st;
}

/* The low 64 bits of an int attribute (flag words and their bits, as Python's & sees them). */
static __inline int get_bits_at(SlotEntry *site, PyObject *obj, PyObject *name,
                                unsigned long long *out)
{
    PyObject *v = ga_at(site, obj, name);
    if (!v)
        return -1;
    if (!PyLong_Check(v)) {
        Py_DECREF(v);
        return 1;
    }
    unsigned long long value = PyLong_AsUnsignedLongLongMask(v);
    Py_DECREF(v);
    if (value == (unsigned long long)-1 && PyErr_Occurred())
        return -1;
    *out = value;
    return 0;
}

static __inline int get_truth_at(SlotEntry *site, PyObject *obj, PyObject *name, int *out)
{
    PyObject *v = peek(site, obj, name);
    if (v == Py_True || v == Py_False) {
        *out = v == Py_True;
        return 0;
    }
    if (!(v = ga_shared(obj, name, site)))
        return -1;
    int r = PyObject_IsTrue(v);
    Py_DECREF(v);
    if (r < 0)
        return -1;
    *out = r;
    return 0;
}

#define get_ll(obj, name, out) get_ll_at(SITE, (obj), (name), (out))
#define get_bits(obj, name, out) get_bits_at(SITE, (obj), (name), (out))
#define get_truth(obj, name, out) get_truth_at(SITE, (obj), (name), (out))

static PyObject *walk_query(PyObject *columns, PyObject *entities, Py_ssize_t x_first,
                            Py_ssize_t x_last, long long y_first, long long y_last,
                            long long qx, long long qy, long long radius, long long type_mask,
                            long long exclude_team);

static PyObject *spatial_query(PyObject *self, PyObject *args)
{
    PyObject *columns, *entities;
    Py_ssize_t x_first, x_last;
    long long y_first, y_last, qx, qy, radius, type_mask, exclude_team;
    PyObject *type_mask_obj;
    if (!PyArg_ParseTuple(args, "O!O!nnLLLLLOL", &PyList_Type, &columns, &PyList_Type,
                          &entities, &x_first, &x_last, &y_first, &y_last, &qx, &qy, &radius,
                          &type_mask_obj, &exclude_team))
        return NULL;
    if (qx > SAFE_LIMIT || qx < -SAFE_LIMIT || qy > SAFE_LIMIT || qy < -SAFE_LIMIT ||
        radius > SAFE_LIMIT || radius < -SAFE_LIMIT)
        Py_RETURN_NONE;
    if (!PyLong_Check(type_mask_obj))
        Py_RETURN_NONE;
    {
        int overflow = 0;
        type_mask = PyLong_AsLongLongAndOverflow(type_mask_obj, &overflow);
        if (type_mask == -1 && PyErr_Occurred())
            return NULL;
        if (overflow)
            Py_RETURN_NONE;
    }
    return walk_query(columns, entities, x_first, x_last, y_first, y_last, qx, qy, radius,
                      type_mask, exclude_team);
}

/* The bucket walk of spatial_query (inputs already range-checked): a new list, Py_None
 * (new reference) to fall back, or NULL on error. */
static PyObject *walk_query(PyObject *columns, PyObject *entities, Py_ssize_t x_first,
                            Py_ssize_t x_last, long long y_first, long long y_last,
                            long long qx, long long qy, long long radius, long long type_mask,
                            long long exclude_team)
{
    if (x_first < 0 || x_last >= PyList_GET_SIZE(columns))
        Py_RETURN_NONE;
    Py_ssize_t count = PyList_GET_SIZE(entities);
    unsigned char *seen = (unsigned char *)calloc(count > 0 ? count : 1, 1);
    if (!seen)
        return PyErr_NoMemory();
    PyObject *result = PyList_New(0);
    if (!result) {
        free(seen);
        return NULL;
    }
    for (Py_ssize_t cx = x_first; cx <= x_last; cx++) {
        PyObject *column = PyList_GET_ITEM(columns, cx);
        if (!PyList_Check(column))
            goto fallback;
        Py_ssize_t pairs = PyList_GET_SIZE(column);
        for (Py_ssize_t j = 0; j < pairs; j++) {
            PyObject *pair = PyList_GET_ITEM(column, j);
            if (!PyTuple_Check(pair) || PyTuple_GET_SIZE(pair) != 2)
                goto fallback;
            long long cy = PyLong_AsLongLong(PyTuple_GET_ITEM(pair, 0));
            if (cy == -1 && PyErr_Occurred())
                goto error;
            if (cy < y_first)
                continue;
            if (cy > y_last)
                break;
            PyObject *slots = PyTuple_GET_ITEM(pair, 1);
            if (!PyList_Check(slots))
                goto fallback;
            for (Py_ssize_t k = 0; k < PyList_GET_SIZE(slots); k++) {
                Py_ssize_t slot = PyLong_AsSsize_t(PyList_GET_ITEM(slots, k));
                if (slot == -1 && PyErr_Occurred())
                    goto error;
                if (slot < 0 || slot >= count)
                    goto fallback;
                if (seen[slot])
                    continue;
                seen[slot] = 1;
                PyObject *entity = PyList_GET_ITEM(entities, slot);
                long long value, x, y, collision_radius;
                int status;
                if (type_mask >= 1) {
                    status = get_ll(entity, STR_TYPE, &value);
                    if (status < 0)
                        goto error;
                    if (status > 0 || value < 0 || value > 62)
                        goto fallback;
                    if (!((type_mask >> value) & 1))
                        continue;
                }
                if (exclude_team != -1) {
                    status = get_ll(entity, STR_SIDE, &value);
                    if (status < 0)
                        goto error;
                    if (status > 0)
                        goto fallback;
                    if ((value == NEUTRAL_SIDE ? 2 : (value & 1)) == exclude_team)
                        continue;
                }
                if ((status = get_ll(entity, STR_X, &x)) != 0 ||
                    (status = get_ll(entity, STR_Y, &y)) != 0 ||
                    (status = get_ll(entity, STR_RADIUS, &collision_radius)) != 0) {
                    if (status < 0)
                        goto error;
                    goto fallback;
                }
                long long dx = qx - x, dy = qy - y, squared;
                if (-GUARD_LIMIT <= dx && dx <= GUARD_LIMIT && -GUARD_LIMIT <= dy &&
                    dy <= GUARD_LIMIT) {
                    long long a = dx * dx, b = dy * dy;
                    squared = b < INT_MAX32 - a ? a + b : INT_MAX32;
                } else {
                    squared = INT_MAX32;
                }
                long long reach = collision_radius + radius;
                long long reach_squared = reach * reach;
                if (reach_squared > INT_MAX32)
                    reach_squared = w32((uint64_t)reach_squared);
                if (squared < reach_squared) {
                    if (PyList_Append(result, entity) < 0)
                        goto error;
                }
            }
        }
    }
    free(seen);
    return result;
fallback:
    free(seen);
    Py_DECREF(result);
    Py_RETURN_NONE;
error:
    free(seen);
    Py_DECREF(result);
    return NULL;
}

/* ------------------------------------------------------------------------------------
 * Targeting (ABI 2): crsim.targeting's validator, the candidate selector's loop and the
 * reference range test. Every attribute is read live from the Python objects; a value
 * that is not an int inside +-2^30 where an int is compared (or any unexpected shape)
 * makes the function answer "fall back" before it decides, and the Python code runs.
 * All three mirror side-effect-free Python (validate, range tests, priority; the only
 * callbacks are a view's acceptance, the deprioritizing-buff query and the Python
 * validator itself, all pure), so the scan may test a candidate's cheap geometric
 * filters before its validation without changing the answer.
 * ------------------------------------------------------------------------------------ */

#define NAMES(X) \
    X(entity) X(config) X(acceptance) X(hit_points_present) X(hit_points) \
    X(hidden_countdown_ms) X(buff_component_present) X(summoner_tower_entity) X(id) \
    X(alive) X(flags) X(flag_bits) X(untargetable) X(building) X(air) X(king_candidate) \
    X(targetable) X(state) X(deploy_countdown) X(crown_tower) X(squared_distance_reduction) \
    X(pending_damage_amount) X(owner) X(hit_target_ids) X(alive_check_bypass) X(reference) \
    X(special_load_pending) X(attack_sequence_index) X(movement_component_active) \
    X(special_range) X(dash_count) X(target_only_buildings) X(suck_elixir_speed) \
    X(target_only_troops) X(do_not_target_towers) X(target_only_towers) \
    X(target_only_king_tower) X(attacks_air) X(attacks_ground) X(attack_sequence_mode) \
    X(has_projectile) X(is_building) X(range) X(dash_cooldown) X(dash_max_range) \
    X(sight_clip) X(sight_clip_side) X(target_lowest_hp) X(ignore_targets_with_buff) \
    X(deprioritize_targets_with_buff) X(config_key) X(building_target) X(is_summoner_tower) \
    X(sight_range_for_characters) X(minimum_range) X(attack_sequence_step_ids) \
    X(attack_sequence_step_before_start) X(attack_sequence_entries) X(range_override) \
    X(minimum_range_override) X(lane) X(movement_active) X(width) X(high) X(cells) \
    X(entities) X(_slots) X(_touched) X(_columns) X(populated) X(free_result_lists) \
    X(_build_columns) X(_boxes) X(clear)

#define DECLARE_NAME(n) static PyObject *N_##n;
NAMES(DECLARE_NAME)
static PyObject *HEIST_KEY; /* ValidatorQueries.excluded_config_key() */

#define TYPE_CHARACTER 5
#define TYPE_CONTACT 3
#define CONTACT_RANGE 250
#define NO_OVERRIDE (-1)
#define NO_SEQUENCE_STEP (-1)

static inline long long guarded_sq(long long dx, long long dy)
{
    if (dx < -GUARD_LIMIT || dx > GUARD_LIMIT || dy < -GUARD_LIMIT || dy > GUARD_LIMIT)
        return INT_MAX32;
    long long a = dx * dx, b = dy * dy;
    return b < INT_MAX32 - a ? a + b : INT_MAX32;
}

/* fixedmath.squared_distance(px, py, x, y): the guarded sum of the wrapped separation. */
static inline long long squared_distance(long long px, long long py, long long x, long long y)
{
    return guarded_sq(w32((uint64_t)(x - px)), w32((uint64_t)(y - py)));
}

/* targeting._ucmp(a, b) > 0: Integer.compareUnsigned of the two 32-bit words. */
static inline int ucmp_gt(long long a, long long b) { return (uint32_t)a > (uint32_t)b; }

static int team_of(long long side) { return side == NEUTRAL_SIDE ? 2 : (int)(side & 1); }

/* The attacker side of a validation or scan, read once per call. */
typedef struct {
    PyObject *t;                         /* borrowed */
    PyObject *owner, *cfg, *hit_ids;     /* owned */
    long long owner_type, owner_team, ox, oy;
    long long special_range, dash_count, suck_elixir_speed, attack_sequence_mode;
    int alive_check_bypass, only_buildings, only_troops, no_towers, only_towers, only_king;
    int attacks_air, attacks_ground, has_projectile, owner_building;
    /* the scan's columns */
    int is_building, lowest_hp, ignore_buff, deprio;
    long long range, dash_cooldown, dash_max_range, clip, clip_side;
} Attacker;

static void attacker_clear(Attacker *a)
{
    Py_CLEAR(a->owner);
    Py_CLEAR(a->cfg);
    Py_CLEAR(a->hit_ids);
}

static int attacker_load(Attacker *a, PyObject *t, int scan)
{
    long long side;
    memset(a, 0, sizeof(*a));
    a->t = t;
    if (!(a->owner = ga(t, N_owner)) || !(a->cfg = ga(t, N_config)))
        return -1;
    PyObject *o = a->owner, *c = a->cfg;
    TRY(get_ll(o, STR_TYPE, &a->owner_type));
    TRY(get_ll(o, STR_SIDE, &side));
    a->owner_team = team_of(side);
    TRY(get_truth(t, N_alive_check_bypass, &a->alive_check_bypass));
    TRY(get_ll(c, N_special_range, &a->special_range));
    TRY(get_ll(c, N_dash_count, &a->dash_count));
    if (a->special_range > 0 || a->dash_count > 0) {
        if (!(a->hit_ids = ga(t, N_hit_target_ids)))
            return -1;
    }
    TRY(get_truth(c, N_target_only_buildings, &a->only_buildings));
    TRY(get_ll(c, N_suck_elixir_speed, &a->suck_elixir_speed));
    TRY(get_truth(c, N_target_only_troops, &a->only_troops));
    TRY(get_truth(c, N_do_not_target_towers, &a->no_towers));
    TRY(get_truth(c, N_target_only_towers, &a->only_towers));
    TRY(get_truth(c, N_target_only_king_tower, &a->only_king));
    TRY(get_truth(c, N_attacks_air, &a->attacks_air));
    TRY(get_truth(c, N_attacks_ground, &a->attacks_ground));
    TRY(get_ll(c, N_attack_sequence_mode, &a->attack_sequence_mode));
    TRY(get_truth(c, N_has_projectile, &a->has_projectile));
    if (!scan)
        return 0;
    TRY(get_ll(o, STR_X, &a->ox));
    TRY(get_ll(o, STR_Y, &a->oy));
    TRY(get_truth(o, N_building, &a->owner_building));
    TRY(get_truth(c, N_is_building, &a->is_building));
    TRY(get_truth(c, N_target_lowest_hp, &a->lowest_hp));
    TRY(get_truth(c, N_ignore_targets_with_buff, &a->ignore_buff));
    TRY(get_truth(c, N_deprioritize_targets_with_buff, &a->deprio));
    TRY(get_ll(c, N_range, &a->range));
    TRY(get_ll(c, N_dash_cooldown, &a->dash_cooldown));
    TRY(get_ll(c, N_dash_max_range, &a->dash_max_range));
    TRY(get_ll(c, N_sight_clip, &a->clip));
    TRY(get_ll(c, N_sight_clip_side, &a->clip_side));
    return 0;
}

/* The candidate side: what the validator, the filters and the priority read. */
typedef struct {
    PyObject *view;              /* borrowed */
    PyObject *entity, *config;   /* owned */
    int alive, building, air, tower_flag, presence;
} Target;

static void target_clear(Target *g)
{
    Py_CLEAR(g->entity);
    Py_CLEAR(g->config);
}

static int target_load(Target *g, PyObject *view)
{
    unsigned long long bits;
    memset(g, 0, sizeof(*g));
    g->view = view;
    if (!(g->entity = ga(view, N_entity)) || !(g->config = ga(view, N_config)))
        return -1;
    PyObject *e = g->entity;
    TRY(get_truth(e, N_alive, &g->alive));
    TRY(get_truth(e, N_building, &g->building));
    TRY(get_truth(e, N_air, &g->air));
    TRY(get_bits(e, N_king_candidate, &bits));
    g->tower_flag = (bits & 1) != 0;
    TRY(get_bits(e, N_targetable, &bits));
    g->presence = (bits & 1) != 0;
    return 0;
}

/* TargetView.accepts_attacker(owner, False) as an object (new reference). */
static PyObject *accepts(PyObject *view, PyObject *owner)
{
    PyObject *acceptance = ga(view, N_acceptance);
    if (!acceptance)
        return NULL;
    if (acceptance == Py_None) {
        Py_DECREF(acceptance);
        Py_RETURN_TRUE;
    }
    PyObject *r = PyObject_CallFunctionObjArgs(acceptance, owner, Py_False, NULL);
    Py_DECREF(acceptance);
    return r;
}

/* targeting._accepted: `hit_points_present and accepts_attacker(owner, False)`, the
 * same object Python's `and` answers. */
static int accepted(Attacker *a, Target *g, PyObject **out)
{
    PyObject *present = ga(g->view, N_hit_points_present);
    if (!present)
        return -1;
    int r = PyObject_IsTrue(present);
    if (r < 0) {
        Py_DECREF(present);
        return -1;
    }
    if (!r) {
        *out = present;
        return 0;
    }
    Py_DECREF(present);
    if (!(*out = accepts(g->view, a->owner)))
        return -1;
    return 0;
}

static int air_only_gate(Attacker *a, Target *g)
{
    return a->attacks_air && !a->attacks_ground && g->presence && g->air;
}

static int config_truth(Target *g, PyObject *name, int *out)
{
    if (g->config == Py_None) {
        *out = 0;
        return 0;
    }
    return get_truth(g->config, name, out);
}

#define DECIDE(value)        \
    do {                     \
        *out = (value);      \
        Py_INCREF(*out);     \
        return 0;            \
    } while (0)

/* reference_validator_validate + shared_validate for a target loaded in g, with the
 * standard ValidatorQueries answers (the caller checked the queries' class). 0 with
 * *out set, 1 to fall back to Python, -1 on error. */
static int c_validate(Attacker *a, Target *g, long long mode, PyObject **out)
{
    PyObject *e = g->entity;
    long long v;
    int flag;
    unsigned long long word, bit;
    if (a->special_range > 0 || a->dash_count > 0) {
        PyObject *id = ga(e, N_id);
        if (!id)
            return -1;
        int has = PySequence_Contains(a->hit_ids, id);
        Py_DECREF(id);
        if (has < 0)
            return -1;
        if (has)
            DECIDE(Py_False);
    }
    if (!a->alive_check_bypass && !g->alive)
        DECIDE(Py_False);
    /* shared_validate(t, target, False, only_buildings, False, mode & 1, queries) */
    if (e == a->owner)
        DECIDE(Py_False);
    TRY(get_ll(e, STR_SIDE, &v));
    if (team_of(v) == a->owner_team)
        DECIDE(Py_False);
    TRY(get_bits(e, N_flags, &word));
    {
        PyObject *fb = ga(e, N_flag_bits);
        if (!fb)
            return -1;
        int st = get_bits(fb, N_untargetable, &bit);
        Py_DECREF(fb);
        if (st)
            return st;
    }
    if (word & bit)
        DECIDE(Py_False);
    /* owner_ignores: False */
    if (a->owner_type == TYPE_CHARACTER) {
        TRY(get_ll(e, STR_TYPE, &v));
        if (v == TYPE_CONTACT) {
            PyObject *r = accepts(g->view, a->owner);
            if (!r)
                return -1;
            int yes = PyObject_IsTrue(r);
            Py_DECREF(r);
            if (yes < 0)
                return -1;
            if (yes)
                DECIDE(Py_True);
        }
    } else {
        if (a->owner_type == TYPE_CONTACT)
            DECIDE(Py_False); /* non_character_owner_accepts: False */
        return accepted(a, g, out);
    }
    if (g->config != Py_None) {
        PyObject *key = ga(g->config, N_config_key);
        if (!key)
            return -1;
        int same = 0;
        if (key != Py_None)
            same = PyObject_RichCompareBool(key, HEIST_KEY, Py_EQ);
        Py_DECREF(key);
        if (same < 0)
            return -1;
        if (same)
            DECIDE(Py_False);
    }
    if (a->only_buildings) {
        if (!g->building && !air_only_gate(a, g))
            DECIDE(Py_False);
        if (!g->building && !g->tower_flag) {
            if (!g->presence)
                DECIDE(Py_False);
            TRY(config_truth(g, N_building_target, &flag));
            if (!flag)
                DECIDE(Py_False);
        }
        if (a->suck_elixir_speed >= 1 && !g->tower_flag) {
            TRY(config_truth(g, N_is_summoner_tower, &flag));
            if (!flag)
                DECIDE(Py_False);
        }
    }
    if (a->only_troops && g->building)
        DECIDE(Py_False);
    if (a->no_towers || a->only_towers) {
        TRY(get_truth(g->view, N_summoner_tower_entity, &flag));
        if (a->no_towers && (flag || g->tower_flag))
            DECIDE(Py_False);
        if (a->only_towers && !g->tower_flag && !flag && !air_only_gate(a, g))
            DECIDE(Py_False);
    }
    if (a->only_king && !g->tower_flag && !air_only_gate(a, g))
        DECIDE(Py_False);
    if (g->air && !a->attacks_air)
        DECIDE(Py_False);
    /* tower_flag: avatar_count() is 2, so neither the 4- nor the 6-avatar rule applies */
    if (!g->air && !a->attacks_ground && a->attacks_air)
        DECIDE(Py_False);
    if (a->attack_sequence_mode != 0 && g->presence)
        return 1; /* attack_sequence_rejects: the Python queries answer */
    /* ignore_targets_with_buff: carries_ignored_buff() is False */
    if (g->presence) {
        TRY(get_ll(e, N_state, &v));
        if (v == 5 && !a->attacks_air)
            DECIDE(Py_False);
        if (v == 7)
            DECIDE(Py_False);
        if (v == 4) {
            TRY(get_ll(e, N_deploy_countdown, &v));
            if (v > 0)
                DECIDE(Py_False);
        }
    }
    if (a->has_projectile && (mode & 1)) {
        /* With no pending damage the rule answers _accepted, unkillable or not. */
        TRY(get_ll(e, N_pending_damage_amount, &v));
        if (v != 0)
            return 1;
    }
    return accepted(a, g, out);
}

/* The validator through Python, for a candidate the C validator hands back. */
static PyObject *python_validate(PyObject *fn, Attacker *a, PyObject *view, long long mode,
                                 PyObject *vq)
{
    PyObject *m = PyLong_FromLongLong(mode);
    if (!m)
        return NULL;
    PyObject *r = PyObject_CallFunctionObjArgs(fn, a->t, view, m, vq, NULL);
    Py_DECREF(m);
    return r;
}

/* target_validate(t, target, mode) -> the validator's answer, or None to fall back. */
static PyObject *target_validate(PyObject *self, PyObject *args)
{
    PyObject *t, *view, *mode_obj;
    long long mode;
    if (!PyArg_ParseTuple(args, "OOO", &t, &view, &mode_obj))
        return NULL;
    if (view == Py_None)
        Py_RETURN_FALSE;
    int st = as_ll(mode_obj, &mode);
    if (st < 0)
        return NULL;
    if (st)
        Py_RETURN_NONE;
    Attacker a;
    Target g;
    PyObject *out = NULL;
    memset(&g, 0, sizeof(g));
    st = attacker_load(&a, t, 0);
    if (!st)
        st = target_load(&g, view);
    if (!st)
        st = c_validate(&a, &g, mode, &out);
    target_clear(&g);
    attacker_clear(&a);
    if (st < 0)
        return NULL;
    if (st)
        Py_RETURN_NONE;
    return out;
}

/* TargetPriority.priority for a validated candidate: 1 preferred, 0 ordinary, -1 error. */
static int priority_of(Attacker *a, Target *g, PyObject *deprio_fn)
{
    int flag;
    if (a->owner_type != TYPE_CHARACTER)
        return 0;
    if (a->only_buildings) {
        if (g->building)
            return 1;
        if (g->presence && g->config != Py_None) {
            if (get_truth(g->config, N_building_target, &flag))
                return -1;
            if (flag)
                return 1;
        }
    }
    if (!a->ignore_buff || !g->presence || !a->deprio)
        return 0;
    if (get_truth(g->view, N_buff_component_present, &flag))
        return -1;
    if (!flag)
        return 1;
    PyObject *r = PyObject_CallFunctionObjArgs(deprio_fn, g->view, NULL);
    if (!r)
        return -1;
    int yes = PyObject_IsTrue(r);
    Py_DECREF(r);
    if (yes < 0)
        return -1;
    return yes ? 0 : 1;
}

/* One candidate of the scan: 0 skipped, 1 kept (*prio, *reduced, *hp set), 2 fall back,
 * -1 error. */
static int scan_one(Attacker *a, Target *g, long long sight, long long minimum,
                    long long building_extra, long long crown_extra, int use_all,
                    int buildings_only, PyObject *py_validate, PyObject *vq,
                    PyObject *deprio_fn, int *prio, long long *reduced_out, long long *hp_out)
{
    long long v, cx, cy, r, reduction;
    int st, flag;
    PyObject *e = g->entity;
    if (!g->alive)
        return 0;
    if (buildings_only && !g->building)
        return 0;
    if ((st = get_ll(g->view, N_hidden_countdown_ms, &v)))
        return st < 0 ? -1 : 2;
    if (v > 0)
        return 0;
    if ((st = get_ll(e, STR_X, &cx)) || (st = get_ll(e, STR_Y, &cy)) ||
        (st = get_ll(e, STR_RADIUS, &r)))
        return st < 0 ? -1 : 2;
    if (minimum >= 1) {
        /* RangeTest.range_test(candidate, owner.x, owner.y, 0, minimum, True) */
        long long inner = w32((uint64_t)((r + minimum) * (r + minimum)));
        if (!(squared_distance(cx, cy, a->ox, a->oy) >= inner))
            return 0;
    }
    long long squared = squared_distance(a->ox, a->oy, cx, cy);
    if ((st = get_ll(e, N_squared_distance_reduction, &reduction)))
        return st < 0 ? -1 : 2;
    long long reach = r + sight;
    int tower_like = 0;
    if (!a->is_building && g->presence && g->config != Py_None) {
        if ((st = get_ll(g->config, N_sight_range_for_characters, &v)))
            return st < 0 ? -1 : 2;
        if (v >= 1) {
            reach = (v > a->range ? v : a->range) + r;
            if (a->dash_cooldown > 0)
                reach = (reach > a->dash_max_range ? reach : a->dash_max_range) + r;
            tower_like = 1;
        }
    }
    if ((st = get_truth(e, N_crown_tower, &flag)))
        return st < 0 ? -1 : 2;
    long long extra = flag ? crown_extra : (g->building ? building_extra : 0);
    long long total = extra + reach;
    long long reduced = squared - reduction;
    if (reduced < 0)
        reduced = 0;
    if (ucmp_gt(reduced, w32((uint64_t)(total * total))) && !use_all)
        return 0;
    if (!(a->clip < 1 || use_all || tower_like || a->owner_building)) {
        long long behind = total - a->clip;
        if (behind < 0)
            behind = 0;
        long long dy = cy - a->oy;
        if (a->owner_team == 0) {
            if (dy < -behind)
                return 0;
        } else if (dy > behind) {
            return 0;
        }
    }
    if (!(tower_like || use_all || a->clip_side < 1)) {
        long long sideways = total - a->clip_side;
        if (sideways < 0)
            sideways = 0;
        long long dx = cx - a->ox;
        if (ucmp_gt(dx < 0 ? -dx : dx, sideways))
            return 0;
    }
    PyObject *answer = NULL;
    st = c_validate(a, g, 1, &answer);
    if (st < 0)
        return -1;
    if (st)
        answer = python_validate(py_validate, a, g->view, 1, vq);
    if (!answer)
        return -1;
    flag = PyObject_IsTrue(answer);
    Py_DECREF(answer);
    if (flag < 0)
        return -1;
    if (!flag)
        return 0;
    if (a->lowest_hp) {
        PyObject *present = ga(g->view, N_hit_points_present);
        if (!present)
            return -1;
        flag = PyObject_IsTrue(present);
        Py_DECREF(present);
        if (flag < 0)
            return -1;
        if (flag) {
            if ((st = get_ll(g->view, N_hit_points, hp_out)))
                return st < 0 ? -1 : 2;
        } else {
            *hp_out = INT_MAX32;
        }
        return 1;
    }
    int p = priority_of(a, g, deprio_fn);
    if (p < 0)
        return -1;
    *prio = p;
    *reduced_out = reduced;
    return 1;
}

/* The best candidate so far, and whether a kept one takes its place. */
typedef struct {
    long long distance, hp;
    int priority;
} Lead;

static int better(const Attacker *a, Lead *lead, int prio, long long reduced, long long hp)
{
    if (a->lowest_hp) {
        if (hp >= lead->hp)
            return 0;
        lead->hp = hp;
        return 1;
    }
    if (prio <= lead->priority && !(reduced < lead->distance && prio >= lead->priority))
        return 0;
    lead->distance = reduced;
    lead->priority = prio;
    return 1;
}

/* target_scan(t, candidates, sight, minimum, building_extra, crown_extra, use_all,
 *             buildings_only, py_validate, validator_queries, deprioritizing)
 *   -> the best candidate or None, or NotImplemented to run the Python loop.
 * The candidate loop of targeting.candidate_selector_select (MODE_TAKE); py_validate is
 * called as py_validate(t, candidate, 1, validator_queries) where C hands a candidate
 * back, and deprioritizing(candidate) is TargetPriority's buff query. */
static PyObject *target_scan(PyObject *self, PyObject *args)
{
    PyObject *t, *cands, *o_sight, *o_min, *o_bx, *o_cx, *py_validate, *vq, *deprio_fn;
    int use_all, buildings_only;
    long long sight, minimum, building_extra, crown_extra;
    if (!PyArg_ParseTuple(args, "OO!OOOOppOOO", &t, &PyList_Type, &cands, &o_sight, &o_min,
                          &o_bx, &o_cx, &use_all, &buildings_only, &py_validate, &vq,
                          &deprio_fn))
        return NULL;
    int st;
    if ((st = as_ll(o_sight, &sight)) || (st = as_ll(o_min, &minimum)) ||
        (st = as_ll(o_bx, &building_extra)) || (st = as_ll(o_cx, &crown_extra))) {
        if (st < 0)
            return NULL;
        Py_RETURN_NOTIMPLEMENTED;
    }
    Attacker a;
    st = attacker_load(&a, t, 1);
    if (st) {
        attacker_clear(&a);
        if (st < 0)
            return NULL;
        Py_RETURN_NOTIMPLEMENTED;
    }
    /* The list may change under a callback; hold the views we compare. */
    PyObject *items = PySequence_Tuple(cands);
    if (!items) {
        attacker_clear(&a);
        return NULL;
    }
    PyObject *best = Py_None;
    Lead lead = {INT_MAX32, INT_MAX32, 0};
    Py_ssize_t n = PyTuple_GET_SIZE(items);
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *view = PyTuple_GET_ITEM(items, i);
        Target g;
        int prio = 0;
        long long reduced = 0, hp = 0;
        st = target_load(&g, view);
        if (!st)
            st = scan_one(&a, &g, sight, minimum, building_extra, crown_extra, use_all,
                          buildings_only, py_validate, vq, deprio_fn, &prio, &reduced, &hp);
        else if (st > 0)
            st = 2;
        target_clear(&g);
        if (st < 0 || st == 2) {
            Py_DECREF(items);
            attacker_clear(&a);
            if (st < 0)
                return NULL;
            Py_RETURN_NOTIMPLEMENTED;
        }
        if (st == 1 && better(&a, &lead, prio, reduced, hp))
            best = view;
    }
    Py_INCREF(best);
    Py_DECREF(items);
    attacker_clear(&a);
    return best;
}

/* AttackRange.sequence_entry: the entry object (new reference), or NULL with *st set
 * (1 fall back, -1 error). */
static PyObject *sequence_entry(PyObject *t, PyObject *cfg, int *st)
{
    long long index, step;
    PyObject *list;
    if ((*st = get_ll(t, N_attack_sequence_index, &index)))
        return NULL;
    if (index == NO_SEQUENCE_STEP)
        Py_RETURN_NONE;
    /* TargetingConfig.step_id(index) */
    if (!(list = ga(cfg, N_attack_sequence_step_ids))) {
        *st = -1;
        return NULL;
    }
    if (!PyList_Check(list)) {
        Py_DECREF(list);
        *st = 1;
        return NULL;
    }
    if (index < 0 || index >= PyList_GET_SIZE(list)) {
        Py_DECREF(list);
        if ((*st = get_ll(cfg, N_attack_sequence_step_before_start, &step)))
            return NULL;
    } else {
        *st = as_ll(PyList_GET_ITEM(list, index), &step);
        Py_DECREF(list);
        if (*st)
            return NULL;
    }
    /* TargetingConfig.entry(step) */
    if (!(list = ga(cfg, N_attack_sequence_entries))) {
        *st = -1;
        return NULL;
    }
    if (!PyList_Check(list)) {
        Py_DECREF(list);
        *st = 1;
        return NULL;
    }
    PyObject *entry = Py_None;
    if (step >= 0 && step < PyList_GET_SIZE(list))
        entry = PyList_GET_ITEM(list, step);
    Py_INCREF(entry);
    Py_DECREF(list);
    return entry;
}

/* An entry's override column into *value when the entry is not None and overrides. */
static int entry_override(PyObject *entry, PyObject *name, long long *value)
{
    long long v;
    if (entry == Py_None)
        return 0;
    TRY(get_ll(entry, name, &v));
    if (v != NO_OVERRIDE)
        *value = v;
    return 0;
}

/* AttackRange.attack_range(t): ref is t.reference (or None), entry its sequence entry. */
static int attack_range_of(PyObject *t, PyObject *cfg, PyObject *owner, PyObject *ref,
                           PyObject *entry, int add_radius, long long closer, long long moving,
                           long long *range)
{
    long long v;
    int flag;
    if (ref != Py_None) {
        PyObject *rent = ga(ref, N_entity);
        if (!rent)
            return -1;
        int st = get_ll(rent, STR_TYPE, &v);
        Py_DECREF(rent);
        TRY(st);
        if (v == TYPE_CONTACT) {
            *range = CONTACT_RANGE;
            return 0;
        }
    }
    TRY(get_truth(t, N_special_load_pending, &flag));
    if (flag) {
        TRY(get_ll(cfg, N_special_range, range));
    } else {
        TRY(get_ll(cfg, N_range, range));
        TRY(entry_override(entry, N_range_override, range));
    }
    if (add_radius) {
        TRY(get_ll(cfg, STR_RADIUS, &v));
        *range += v;
    }
    if (closer != 0) {
        TRY(get_truth(t, N_movement_component_active, &flag));
        if (flag) {
            TRY(get_ll(cfg, N_attack_sequence_mode, &v));
            if (v != 0) {
                TRY(get_ll(owner, N_state, &v));
                if (v == moving)
                    *range -= closer;
            }
        }
    }
    return 0;
}

/* RangeTest.reference_in_range(t, target, extension) into *out. */
static int in_range_of(PyObject *t, PyObject *target, long long extension, int add_radius,
                       long long closer, long long moving, int *out)
{
    PyObject *cfg = ga(t, N_config), *owner = ga(t, N_owner), *ref = ga(t, N_reference);
    PyObject *tent = ga(target, N_entity), *entry = NULL;
    long long range, minimum, v, ox, oy, tx, ty, radius;
    int st = -1;
    if (!cfg || !owner || !ref || !tent)
        goto done;
    if (!(entry = sequence_entry(t, cfg, &st)) ||
        (st = attack_range_of(t, cfg, owner, ref, entry, add_radius, closer, moving, &range)) ||
        /* AttackRange.min_range(t) */
        (st = get_ll(cfg, N_minimum_range, &minimum)) ||
        (st = entry_override(entry, N_minimum_range_override, &minimum)))
        goto done;
    if (minimum >= 1 && add_radius) {
        if ((st = get_ll(cfg, STR_RADIUS, &v)))
            goto done;
        minimum += v;
    }
    /* RangeTest.range_test(target, owner.x, owner.y, range + extension, minimum, False) */
    if ((st = get_ll(owner, STR_X, &ox)) || (st = get_ll(owner, STR_Y, &oy)) ||
        (st = get_ll(tent, STR_RADIUS, &radius)) || (st = get_ll(tent, STR_X, &tx)) ||
        (st = get_ll(tent, STR_Y, &ty)))
        goto done;
    long long reach = radius + range + extension;
    long long squared = squared_distance(tx, ty, ox, oy);
    *out = squared <= w32((uint64_t)(reach * reach));
    if (minimum >= 1 && *out)
        *out = squared >= w32((uint64_t)((radius + minimum) * (radius + minimum)));
done:
    Py_XDECREF(cfg);
    Py_XDECREF(owner);
    Py_XDECREF(ref);
    Py_XDECREF(tent);
    Py_XDECREF(entry);
    return st;
}

/* reference_in_range(t, target, extension, add_radius, closer, moving_state)
 *   -> RangeTest.reference_in_range(t, target, extension) as True/False, or None to
 *   fall back. add_radius and closer are globals.ADD_CHARACTER_RANGE_TO_RADIUS and
 *   LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER, moving_state targeting.STATE_MOVING. */
static PyObject *reference_in_range(PyObject *self, PyObject *args)
{
    PyObject *t, *target, *o_ext, *o_closer, *o_moving;
    int add_radius, st, inside;
    long long extension, closer, moving;
    if (!PyArg_ParseTuple(args, "OOOpOO", &t, &target, &o_ext, &add_radius, &o_closer,
                          &o_moving))
        return NULL;
    if ((st = as_ll(o_ext, &extension)) || (st = as_ll(o_closer, &closer)) ||
        (st = as_ll(o_moving, &moving)) ||
        (st = in_range_of(t, target, extension, add_radius, closer, moving, &inside))) {
        if (st < 0)
            return NULL;
        Py_RETURN_NONE;
    }
    return PyBool_FromLong(inside);
}

/* default_target_xpos(t, seed, towers, unit_x, unit_y, unit_lane, elapsed_ms,
 *                     py_validate, validator_queries) -> the default target, or
 *   NotImplemented to fall back. DefaultTargetSelection.select_default_target with
 *   standard queries (no alternate seed, tower seed kept, no goal mode, no special
 *   objects, no plugin override; the caller checked) and x-position tower targeting:
 *   the nearest tower by |dx| (another lane's only after the lane restriction time and
 *   when there is more than one), taken when nearer than the seed and valid. */
#define LANE_RESTRICTION_TIME_MS 500

static int default_target_of(PyObject *t, Attacker *att, PyObject *seed, PyObject *towers,
                             long long ux, long long uy, long long lane, long long elapsed,
                             PyObject *py_validate, PyObject *vq, PyObject **out);

static PyObject *default_target_xpos(PyObject *self, PyObject *args)
{
    PyObject *t, *seed, *towers, *o_ux, *o_uy, *o_lane, *o_elapsed, *py_validate, *vq, *out;
    long long ux, uy, lane, elapsed;
    if (!PyArg_ParseTuple(args, "OOO!OOOOOO", &t, &seed, &PyList_Type, &towers, &o_ux, &o_uy,
                          &o_lane, &o_elapsed, &py_validate, &vq))
        return NULL;
    int st;
    if (!(st = as_ll(o_ux, &ux)) && !(st = as_ll(o_uy, &uy)) && !(st = as_ll(o_lane, &lane)) &&
        !(st = as_ll(o_elapsed, &elapsed)))
        st = default_target_of(t, NULL, seed, towers, ux, uy, lane, elapsed, py_validate, vq,
                               &out);
    if (st < 0)
        return NULL;
    if (st)
        Py_RETURN_NOTIMPLEMENTED;
    return out;
}

/* default_target_xpos on read values; att, when given, is t's loaded Attacker. 0 with a new
 * reference in *out, 1 to fall back, -1 on error. */
static int default_target_of(PyObject *t, Attacker *att, PyObject *seed, PyObject *towers,
                             long long ux, long long uy, long long lane, long long elapsed,
                             PyObject *py_validate, PyObject *vq, PyObject **out)
{
    long long v, x, y;
    int st;
    PyObject *items = PySequence_Tuple(towers);
    if (!items)
        return -1;
    PyObject *entity = NULL, *chosen = NULL, *result = NULL;
    long long threshold = INT_MAX32, smallest = INT_MAX32, cx = 0, cy = 0;
#define BAIL(s)              \
    do {                     \
        st = (s);            \
        goto done;           \
    } while (0)
    st = 0;
    if (seed != Py_None) {
        if (!(entity = ga(seed, N_entity)))
            BAIL(-1);
        if ((st = get_ll(entity, STR_X, &x)) || (st = get_ll(entity, STR_Y, &y)))
            goto done;
        Py_CLEAR(entity);
        threshold = squared_distance(ux, uy, x, y);
    }
    Py_ssize_t n = PyTuple_GET_SIZE(items);
    if (n == 0) {
        result = seed;
        goto done;
    }
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *candidate = PyTuple_GET_ITEM(items, i);
        if (!(entity = ga(candidate, N_entity)))
            BAIL(-1);
        PyObject *lane_obj = ga(entity, N_lane);
        if (!lane_obj)
            BAIL(-1);
        st = as_ll(lane_obj, &v);
        Py_DECREF(lane_obj);
        if (st)
            goto done;
        if (v != lane) {
            if (elapsed < LANE_RESTRICTION_TIME_MS || n == 1) {
                Py_CLEAR(entity);
                continue;
            }
        }
        if ((st = get_ll(entity, STR_X, &x)) || (st = get_ll(entity, STR_Y, &y)))
            goto done;
        Py_CLEAR(entity);
        long long dx = x - ux;
        if (dx < 0)
            dx = -dx;
        if (dx < smallest) {
            chosen = candidate;
            smallest = dx;
            cx = x;
            cy = y;
        }
    }
    result = seed;
    if (chosen != NULL) {
        long long a = cx - ux, b = cy - uy;
        if (a < 0)
            a = -a;
        if (b < 0)
            b = -b;
        long long low = a < b ? a : b, high = a < b ? b : a;
        long long distance = high + ((low * 53) >> 7);
        long long score = w32((uint64_t)(distance * distance));
        if (score < threshold) {
            Attacker own;
            Target g;
            PyObject *answer = NULL;
            memset(&g, 0, sizeof(g));
            memset(&own, 0, sizeof(own));
            st = att ? 0 : attacker_load(&own, t, 0);
            if (!att)
                att = &own;
            if (!st)
                st = target_load(&g, chosen);
            if (!st)
                st = c_validate(att, &g, 1, &answer);
            if (st > 0)
                answer = python_validate(py_validate, att, chosen, 1, vq);
            target_clear(&g);
            attacker_clear(&own);
            if (st < 0 || !answer)
                BAIL(-1);
            st = 0;
            int yes = PyObject_IsTrue(answer);
            Py_DECREF(answer);
            if (yes < 0)
                BAIL(-1);
            if (yes)
                result = chosen;
        }
    }
done:
#undef BAIL
    Py_XDECREF(entity);
    if (!st)
        *out = Py_NewRef(result);
    Py_DECREF(items);
    return st;
}

/* ------------------------------------------------------------------------------------
 * SpatialIndex upkeep (ABI 2): crsim.entity.SpatialIndex.rebuild (clear, then insert
 * every entity) and _build_columns.
 * ------------------------------------------------------------------------------------ */

#define MOVING_ENTITY_MARGIN 250

/* Python's floor shift by BUCKET_SHIFT (10) for any sign. */
static inline long long bucket_of(long long v) { return v >= 0 ? v >> 10 : ~((~v) >> 10); }

typedef struct {
    long long x, y, radius;
    int moving;
} Placed;

/* Where one entity was inserted: its buckets, clipped to the index (none: x0 > x1). */
typedef struct {
    int32_t x0, x1, y0, y1;
} Box;

#define MAX_NEAR 1024

/* index_rebuild(index, entities) -> True when done, False (nothing changed) to run the
 * Python rebuild: an entity with a non-int position or radius, or out of +-2^30, or listed
 * twice, or more than MAX_NEAR of them. The buckets are not filled: index._boxes keeps each
 * entity's Box, which the queries here walk, and SpatialIndex._fill_buckets fills the
 * buckets from it if Python code needs them. */
static PyObject *index_rebuild(PyObject *self, PyObject *args)
{
    PyObject *index, *entities, *ents = NULL, *touched = NULL, *slots = NULL, *boxes = NULL;
    PyObject *kept[MAX_NEAR];
    static Box box[MAX_NEAR];
    long long width, high, radius, x, y;
    int st = 0, moving;
    Py_ssize_t count = 0, n;
    if (!PyArg_ParseTuple(args, "OO!", &index, &PyList_Type, &entities))
        return NULL;
    n = PyList_GET_SIZE(entities);
    if (n > MAX_NEAR)
        Py_RETURN_FALSE;
#define STOP(s)              \
    do {                     \
        st = (s);            \
        goto done;           \
    } while (0)
    if ((st = get_ll(index, N_width, &width)) || (st = get_ll(index, N_high, &high)))
        goto done;
    if (width < 1 || high < 1)
        STOP(1);
    /* Read everything first: a fallback must leave the index untouched. */
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *e = PyList_GET_ITEM(entities, i);
        if ((st = get_ll(e, STR_RADIUS, &radius)))
            goto done;
        if (radius < 1)
            continue;
        if ((st = get_ll(e, STR_X, &x)) || (st = get_ll(e, STR_Y, &y)) ||
            (st = get_truth(e, N_movement_active, &moving)))
            goto done;
        for (Py_ssize_t k = 0; k < count; k++)
            if (kept[k] == e)
                STOP(1);
        long long margin = moving ? radius + MOVING_ENTITY_MARGIN : radius;
        long long x0 = bucket_of(x - margin), x1 = bucket_of(x + margin);
        long long y0 = bucket_of(y - margin), y1 = bucket_of(y + margin);
        Box *b = &box[count];
        b->x0 = (int32_t)(x0 > 0 ? x0 : 0);
        b->x1 = (int32_t)(x1 < width - 1 ? x1 : width - 1);
        b->y0 = (int32_t)(y0 > 0 ? y0 : 0);
        b->y1 = (int32_t)(y1 < high - 1 ? y1 : high - 1);
        if (b->x0 > b->x1 || b->y0 > b->y1) {
            b->x0 = b->y0 = 1;
            b->x1 = b->y1 = 0;
        }
        kept[count++] = e;
    }
    if (!(ents = ga(index, N_entities)) || !(slots = ga(index, N__slots)) ||
        !(touched = ga(index, N__touched)))
        STOP(-1);
    if (!PyList_Check(ents) || ents == entities || !PyDict_Check(slots) || !PyList_Check(touched))
        STOP(1);
    if (PyList_GET_SIZE(touched) != 0 || PyDict_GET_SIZE(slots) != 0) {
        /* buckets Python filled: its clear() empties them */
        PyObject *r = PyObject_CallMethodNoArgs(index, N_clear);
        if (!r)
            STOP(-1);
        Py_DECREF(r);
    }
    if (!(boxes = PyBytes_FromStringAndSize((const char *)box, count * (Py_ssize_t)sizeof(Box))))
        STOP(-1);
    if (count == PyList_GET_SIZE(ents)) {
        for (Py_ssize_t i = 0; i < count; i++)
            if (PyList_GET_ITEM(ents, i) != kept[i])
                PyList_SetItem(ents, i, Py_NewRef(kept[i]));
    } else {
        PyObject *fresh = PyList_New(count);
        if (!fresh)
            STOP(-1);
        for (Py_ssize_t i = 0; i < count; i++)
            PyList_SET_ITEM(fresh, i, Py_NewRef(kept[i]));
        int bad = PyList_SetSlice(ents, 0, PyList_GET_SIZE(ents), fresh);
        Py_DECREF(fresh);
        if (bad < 0)
            STOP(-1);
    }
    if (PyObject_SetAttr(index, N__columns, Py_None) < 0 ||
        PyObject_SetAttr(index, N_populated, count ? Py_True : Py_False) < 0 ||
        PyObject_SetAttr(index, N__boxes, boxes) < 0)
        STOP(-1);
done:
#undef STOP
    Py_XDECREF(ents);
    Py_XDECREF(slots);
    Py_XDECREF(touched);
    Py_XDECREF(boxes);
    if (st < 0)
        return NULL;
    return PyBool_FromLong(st == 0);
}

static PyObject *NEAR[MAX_NEAR]; /* borrowed, valid until Python code runs */

/* The bucket walk of SpatialIndex.query over the boxes, into NEAR: the entities whose box
 * meets buckets x_first..x_last, y_first..y_last, in the order the walk first sees them (the
 * first such bucket, x before y, then the slot), past the type mask, the excluded team and
 * the circle test, all read live. 0 with *found set, 1 to fall back, -1 on error. */
static int box_walk(PyObject *boxes, PyObject *entities, long long x_first, long long x_last,
                    long long y_first, long long y_last, long long qx, long long qy,
                    long long radius, long long type_mask, long long exclude, Py_ssize_t *found)
{
    static long long key[MAX_NEAR];
    Py_ssize_t n = PyList_GET_SIZE(entities), count = 0;
    if (!PyBytes_Check(boxes) || n > MAX_NEAR ||
        PyBytes_GET_SIZE(boxes) != n * (Py_ssize_t)sizeof(Box))
        return 1;
    const Box *box = (const Box *)PyBytes_AS_STRING(boxes);
    for (Py_ssize_t i = 0; i < n; i++) {
        const Box *b = &box[i];
        long long cx = b->x0 > x_first ? b->x0 : x_first;
        long long cy = b->y0 > y_first ? b->y0 : y_first;
        if (cx > b->x1 || cx > x_last || cy > b->y1 || cy > y_last)
            continue;
        PyObject *e = PyList_GET_ITEM(entities, i);
        long long value, x, y, r;
        if (type_mask >= 1) {
            TRY(get_ll(e, STR_TYPE, &value));
            if (value < 0 || value > 62)
                return 1;
            if (!((type_mask >> value) & 1))
                continue;
        }
        if (exclude != -1) {
            TRY(get_ll(e, STR_SIDE, &value));
            if (team_of(value) == exclude)
                continue;
        }
        TRY(get_ll(e, STR_X, &x));
        TRY(get_ll(e, STR_Y, &y));
        TRY(get_ll(e, STR_RADIUS, &r));
        long long reach = (r + radius) * (r + radius);
        if (reach > INT_MAX32)
            reach = w32((uint64_t)reach);
        if (guarded_sq(qx - x, qy - y) >= reach)
            continue;
        long long order = (cx << 20) | cy;
        Py_ssize_t at = count++;
        for (; at > 0 && key[at - 1] > order; at--) {
            key[at] = key[at - 1];
            NEAR[at] = NEAR[at - 1];
        }
        key[at] = order;
        NEAR[at] = e;
    }
    *found = count;
    return 0;
}

/* box_query(boxes, entities, x_first, x_last, y_first, y_last, x, y, radius, type_mask,
 *           exclude_team) -> the list spatial_query gives for the filled buckets, or None. */
static PyObject *box_query(PyObject *self, PyObject *args)
{
    PyObject *boxes, *entities, *o[9];
    long long v[9];
    Py_ssize_t found;
    int st = 0;
    if (!PyArg_ParseTuple(args, "OO!OOOOOOOOO", &boxes, &PyList_Type, &entities, &o[0], &o[1],
                          &o[2], &o[3], &o[4], &o[5], &o[6], &o[7], &o[8]))
        return NULL;
    for (int i = 0; i < 9 && !st; i++)
        st = as_ll(o[i], &v[i]);
    if (!st)
        st = box_walk(boxes, entities, v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7], v[8],
                      &found);
    if (st < 0)
        return NULL;
    if (st)
        Py_RETURN_NONE;
    PyObject *result = PyList_New(found);
    for (Py_ssize_t i = 0; result && i < found; i++)
        PyList_SET_ITEM(result, i, Py_NewRef(NEAR[i]));
    return result;
}

/* SpatialIndex.query of a circle by its boxes into NEAR; 1 when the index has none (its
 * buckets are filled) or anything else is out of the ordinary. */
static int box_near(PyObject *index, long long qx, long long qy, long long radius,
                    long long exclude, Py_ssize_t *found)
{
    long long width, high, free_lists;
    PyObject *boxes, *entities;
    *found = 0;
    boxes = ga(index, N__boxes);
    if (!boxes)
        return -1;
    if (boxes == Py_None) {
        Py_DECREF(boxes);
        return 1;
    }
    entities = ga(index, N_entities);
    int st = entities ? (PyList_Check(entities) ? 0 : 1) : -1;
    if (!st && !(st = get_ll(index, N_free_result_lists, &free_lists)) &&
        !(st = get_ll(index, N_width, &width)) && !(st = get_ll(index, N_high, &high))) {
        long long x_low = bucket_of(qx - radius), x_high = bucket_of(qx + radius);
        long long y_low = bucket_of(qy - radius), y_high = bucket_of(qy + radius);
        if (free_lists <= 0)
            st = 1;
        else if (x_low <= x_high && y_low <= y_high)
            st = box_walk(boxes, entities, x_low > 0 ? x_low : 0,
                          x_high < width - 1 ? x_high : width - 1, y_low > 0 ? y_low : 0,
                          y_high < high - 1 ? y_high : high - 1, qx, qy, radius, 0, exclude,
                          found);
    }
    Py_DECREF(boxes);
    Py_XDECREF(entities); /* the index keeps the list, and the list its entities */
    return st;
}

static int cmp_ll(const void *a, const void *b)
{
    long long x = *(const long long *)a, y = *(const long long *)b;
    return (x > y) - (x < y);
}

/* index_columns(cells, touched, width, high) -> SpatialIndex._build_columns' list, or
 * None to run the Python one. */
static PyObject *index_columns(PyObject *self, PyObject *args)
{
    PyObject *cells, *touched;
    Py_ssize_t width, high;
    if (!PyArg_ParseTuple(args, "O!O!nn", &PyList_Type, &cells, &PyList_Type, &touched, &width,
                          &high))
        return NULL;
    Py_ssize_t n = PyList_GET_SIZE(touched);
    if (width < 1 || high < 1 || PyList_GET_SIZE(cells) != width * high)
        Py_RETURN_NONE;
    long long *flats = (long long *)malloc(sizeof(long long) * (n > 0 ? n : 1));
    if (!flats)
        return PyErr_NoMemory();
    for (Py_ssize_t k = 0; k < n; k++) {
        int st = as_ll(PyList_GET_ITEM(touched, k), &flats[k]);
        if (st || flats[k] < 0 || flats[k] >= (long long)width * high) {
            free(flats);
            if (st < 0)
                return NULL;
            Py_RETURN_NONE;
        }
    }
    qsort(flats, (size_t)n, sizeof(long long), cmp_ll);
    PyObject *columns = PyList_New(width);
    if (!columns) {
        free(flats);
        return NULL;
    }
    for (Py_ssize_t cx = 0; cx < width; cx++) {
        PyObject *column = PyList_New(0);
        if (!column)
            goto error;
        PyList_SET_ITEM(columns, cx, column);
    }
    for (Py_ssize_t k = 0; k < n; k++) {
        PyObject *pair = Py_BuildValue("(LO)", flats[k] % high,
                                       PyList_GET_ITEM(cells, (Py_ssize_t)flats[k]));
        if (!pair)
            goto error;
        int bad = PyList_Append(PyList_GET_ITEM(columns, (Py_ssize_t)(flats[k] / high)), pair);
        Py_DECREF(pair);
        if (bad < 0)
            goto error;
    }
    free(flats);
    return columns;
error:
    free(flats);
    Py_DECREF(columns);
    return NULL;
}

/* index_views(index, views, x, y, radius, exclude_team) -> list, or NotImplemented.
 * SelectionChain.candidates after its team choice: SpatialIndex.query of the circle
 * (SpatialQuery(x, y, radius, 0, kings_last=True, False, 0, exclude_team)), crown towers
 * moved to the back as query does, then each entity's registered view (views is keyed
 * by id(entity)) as _views_of maps them. The result-list pool count is left as the
 * query/release pair leaves it. NotImplemented, before anything changes except the
 * lazily built columns, when an input is outside the range the walk handles. */
static PyObject *index_views(PyObject *self, PyObject *args)
{
    PyObject *index, *views, *o_x, *o_y, *o_r, *o_ex;
    long long qx, qy, radius, exclude, free_lists, width, high;
    if (!PyArg_ParseTuple(args, "OO!OOOO", &index, &PyDict_Type, &views, &o_x, &o_y, &o_r, &o_ex))
        return NULL;
    int st;
    if ((st = as_ll(o_x, &qx)) || (st = as_ll(o_y, &qy)) || (st = as_ll(o_r, &radius)) ||
        (st = as_ll(o_ex, &exclude)) || (st = get_ll(index, N_free_result_lists, &free_lists)) ||
        (st = get_ll(index, N_width, &width)) || (st = get_ll(index, N_high, &high))) {
        if (st < 0)
            return NULL;
        Py_RETURN_NOTIMPLEMENTED;
    }
    if (free_lists <= 0)
        return PyList_New(0); /* query answers None, _views_of [] */
    long long x_low = bucket_of(qx - radius), x_high = bucket_of(qx + radius);
    long long y_low = bucket_of(qy - radius), y_high = bucket_of(qy + radius);
    if (x_low > x_high || y_low > y_high)
        return PyList_New(0);
    long long x_first = x_low > 0 ? x_low : 0, x_last = x_high < width - 1 ? x_high : width - 1;
    long long y_first = y_low > 0 ? y_low : 0, y_last = y_high < high - 1 ? y_high : high - 1;
    if (x_first > x_last || y_first > y_last)
        return PyList_New(0);
    PyObject *found = NULL, *result = NULL;
    Py_ssize_t near_count;
    if ((st = box_near(index, qx, qy, radius, exclude, &near_count)) < 0)
        return NULL;
    if (!st) {
        if (!(found = PyList_New(near_count)))
            return NULL;
        for (Py_ssize_t i = 0; i < near_count; i++)
            PyList_SET_ITEM(found, i, Py_NewRef(NEAR[i]));
        goto mapped;
    }
    PyObject *columns = ga(index, N__columns);
    if (!columns)
        return NULL;
    if (columns == Py_None) {
        Py_DECREF(columns);
        if (!(columns = PyObject_CallMethodObjArgs(index, N__build_columns, NULL)))
            return NULL;
    }
    PyObject *entities = ga(index, N_entities);
    if (!entities) {
        Py_DECREF(columns);
        return NULL;
    }
    if (!PyList_Check(columns) || !PyList_Check(entities)) {
        Py_DECREF(columns);
        Py_DECREF(entities);
        Py_RETURN_NOTIMPLEMENTED;
    }
    found = walk_query(columns, entities, (Py_ssize_t)x_first, (Py_ssize_t)x_last, y_first,
                       y_last, qx, qy, radius, 0, exclude);
    Py_DECREF(columns);
    Py_DECREF(entities);
    if (!found)
        return NULL;
    if (found == Py_None) {
        Py_DECREF(found);
        Py_RETURN_NOTIMPLEMENTED;
    }
mapped:
    /* kings_last: scanned from the back, each crown tower moved to the end. */
    for (Py_ssize_t i = PyList_GET_SIZE(found) - 1; i >= 0; i--) {
        int crown;
        if ((st = get_truth(PyList_GET_ITEM(found, i), N_crown_tower, &crown)))
            goto error;
        if (crown) {
            PyObject *e = PyList_GET_ITEM(found, i);
            Py_INCREF(e);
            if (PySequence_DelItem(found, i) < 0 || PyList_Append(found, e) < 0) {
                Py_DECREF(e);
                goto error;
            }
            Py_DECREF(e);
        }
    }
    if (!(result = PyList_New(0)))
        goto error;
    for (Py_ssize_t i = 0; i < PyList_GET_SIZE(found); i++) {
        PyObject *key = PyLong_FromVoidPtr(PyList_GET_ITEM(found, i));
        if (!key)
            goto error;
        PyObject *view = PyDict_GetItemWithError(views, key);
        Py_DECREF(key);
        if (view) {
            if (view != Py_None && PyList_Append(result, view) < 0)
                goto error;
        } else if (PyErr_Occurred()) {
            goto error;
        }
    }
    Py_DECREF(found);
    return result;
error:
    Py_XDECREF(found);
    Py_XDECREF(result);
    return NULL;
}

/* ------------------------------------------------------------------------------------
 * Movement (ABI 3): one whole visit of Battle._movement_visit for a unit that is not a
 * rider. It reads the live objects, works in locals and writes everything at the end, so
 * the answer "fall back" (False) always comes before any change and the Python visit runs.
 * Mirrors crsim.movement (movement_visit, prepare_route, route_follow, avoidance,
 * push_pass, select_waypoint, displacement, grid_move, _substep_loop, _tail_displace),
 * battle.UnitMovementQueries and the MovementQueries defaults it keeps (no modifier
 * component, no push displacement, no touchdown mode, no game mode goal).
 * Left to Python: the first visit (row columns), a charge, a jump, a dash, a pushback, a
 * block countdown, an explicit goal, NO_MOVE, stop/wait columns and the rarer states.
 * A ground unit whose route must be searched again calls the Python helper
 * battle._searched_route, which changes nothing.
 * ------------------------------------------------------------------------------------ */

#define MOVEMENT_NAMES(X) \
    X(movement_config) X(movement) X(movement_queries) X(target) X(speed_config) X(time_ms) \
    X(grid) X(index) X(movement_globals) X(units) X(views) X(kind) X(ability_until_ms) \
    X(stun_until_ms) X(status_buffs) X(slow_until_ms) X(slow_multiplier) \
    X(hit_speed_multiplier) X(status_multiplier) X(z) X(height_offset) X(dir_x) X(dir_y) \
    X(mass) X(movement_component) X(attached) X(clone) X(beside_another_building) \
    X(block_countdown_ms) X(targeting_component_active) X(dash_windup_ms) X(resume_delay_ms) \
    X(last_reference_x) X(last_reference_y) X(row_columns) X(flying_height) \
    X(fly_direct_paths) X(jump_enabled) X(stop_movement_after_ms) X(speed) X(block_countdown) \
    X(pushback_in_flight) X(explicit_x) X(explicit_y) X(route) X(route_leads_away) \
    X(charge_progress) X(move_time_ms) X(move_time_ms_copy) X(avoidance_blend) \
    X(waypoint_reached) X(push_x) X(push_y) X(push_count) X(work_vector) X(push_stuck) \
    X(push_unclamped) X(route_dir_x) X(route_dir_y) X(_nodes) X(height) X(tile_map) X(_bits) \
    X(change_flags) X(friendly_only_occlusions)
MOVEMENT_NAMES(DECLARE_NAME)

/* movement_setup's arguments, and the flag bits read from DEFAULT_FLAGS. */
static PyObject *MV_FLAGS, *MV_QUERIES, *MV_ROUTE, *MV_SEARCH;
static unsigned long long F_DASHING, F_NO_MOVE, F_NO_MOVE_ATTRACT, F_NO_COLLIDE, F_NO_AVOID, F_NO_PHYSICAL,
    F_OBSTACLE, F_NO_ENEMY_PUSH, F_NO_ALLY_PUSH;

#define ST_STANDING 0
#define ST_MOVING 1
#define ST_ATTACKING 2
#define ST_DASHING 3
#define ST_DEPLOYING 4
#define ST_JUMPING 5
#define ST_CLONE_SETUP 8
#define ST_CASTING 10
#define ST_WAITING_TO_DEPLOY 11
#define ST_FOLLOWING_REMOVED 12
#define ST_FOLLOWING_REMOVED_BUILDING 13
#define CELL 500

typedef struct {
    /* owned */
    PyObject *config, *component, *queries, *target, *speed_config, *grid, *index, *units,
        *views, *work, *nodes, *bits, *reference, *ref_entity;
    /* borrowed */
    PyObject *battle, *unit, *owner;
    long long width, height, time_ms;
    /* the owner */
    long long side, type, state, x, y, dir_x, dir_y, z, radius, mass, block_ms;
    unsigned long long flags;
    int air;
    /* the component */
    long long blend, push_x, push_y, push_count, stuck, unclamped, pushed_before;
    long long reached, move_time, move_copy, rdx, rdy, work_x, work_y, leads_away;
    /* the values read, to write only what changed */
    long long x0, y0, dir_x0, dir_y0, blend0, reached0, move_time0, move_copy0, rdx0, rdy0;
    long long leads0;
    /* the route: nodes[0..count), or the one cell `single` when nodes is NULL */
    long long single;
    Py_ssize_t count, count0;
    int new_route;
    /* targeting */
    int targeting_on, special_load, has_reference, add_radius, jump;
    long long windup, resume_delay, closer;
    Py_ssize_t near_count;
} Visit;

static unsigned int SEEN[MAX_NEAR], SEEN_STAMP;

static void visit_clear(Visit *v)
{
    Py_XDECREF(v->config);
    Py_XDECREF(v->component);
    Py_XDECREF(v->queries);
    Py_XDECREF(v->target);
    Py_XDECREF(v->speed_config);
    Py_XDECREF(v->grid);
    Py_XDECREF(v->index);
    Py_XDECREF(v->units);
    Py_XDECREF(v->views);
    Py_XDECREF(v->work);
    Py_XDECREF(v->nodes);
    Py_XDECREF(v->bits);
    Py_XDECREF(v->reference);
    Py_XDECREF(v->ref_entity);
}

#define OWN(slot, obj, name)               \
    do {                                   \
        if (!((slot) = ga((obj), (name)))) \
            return -1;                     \
    } while (0)

static inline long long div0(long long a, long long b) { return b ? a / b : 0; }
static inline long long floordiv(long long a, long long b)
{
    long long q = a / b;
    return (a % b != 0 && ((a < 0) != (b < 0))) ? q - 1 : q;
}

static long long isqrt_ll(long long n)
{
    long long r = (long long)sqrt((double)n);
    while (r * r > n)
        r--;
    while ((r + 1) * (r + 1) <= n)
        r++;
    return r;
}

/* fixedmath.guarded_distance */
static long long guarded_dist(long long dx, long long dy)
{
    long long s = guarded_sq(dx, dy);
    return s == INT_MAX32 ? SATURATED_DISTANCE : isqrt_ll(s);
}

/* fixedmath.normalize; answers the original length */
static long long normalize2(long long *x, long long *y, long long scale)
{
    long long length = guarded_dist(*x, *y);
    if (length != 0) {
        *x = w32((uint64_t)(*x * scale)) / length;
        *y = w32((uint64_t)(*y * scale)) / length;
    }
    return length;
}

/* The flag word of an entity whose flag_bits are the loaded table's. */
static int entity_flags(PyObject *e, unsigned long long *out)
{
    PyObject *bits = ga(e, N_flag_bits);
    if (!bits)
        return -1;
    Py_DECREF(bits);
    if (bits != MV_FLAGS)
        return 1;
    return get_bits(e, N_flags, out);
}

static int z_total(PyObject *e, long long *out)
{
    long long z, h;
    TRY(get_ll(e, N_z, &z));
    TRY(get_ll(e, N_height_offset, &h));
    *out = z + h;
    return 0;
}

/* BattleNeighbours.near into NEAR: SpatialIndex.query of a plain circle. */
static int near_query(Visit *v, long long qx, long long qy, long long radius)
{
    long long width, high, free_lists;
    int boxed = box_near(v->index, qx, qy, radius, -1, &v->near_count);
    if (boxed <= 0)
        return boxed;
    v->near_count = 0;
    TRY(get_ll(v->index, N_free_result_lists, &free_lists));
    if (free_lists <= 0)
        return 1;
    TRY(get_ll(v->index, N_width, &width));
    TRY(get_ll(v->index, N_high, &high));
    long long x_low = bucket_of(qx - radius), x_high = bucket_of(qx + radius);
    long long y_low = bucket_of(qy - radius), y_high = bucket_of(qy + radius);
    long long x_first = x_low > 0 ? x_low : 0, x_last = x_high < width - 1 ? x_high : width - 1;
    long long y_first = y_low > 0 ? y_low : 0, y_last = y_high < high - 1 ? y_high : high - 1;
    if (x_low > x_high || y_low > y_high || x_first > x_last || y_first > y_last)
        return 0;
    PyObject *columns = ga(v->index, N__columns);
    if (!columns)
        return -1;
    if (columns == Py_None) {
        Py_DECREF(columns);
        if (!(columns = PyObject_CallMethodNoArgs(v->index, N__build_columns)))
            return -1;
    }
    PyObject *entities = ga(v->index, N_entities);
    if (!entities) {
        Py_DECREF(columns);
        return -1;
    }
    int st = 1;
    Py_ssize_t count;
    if (!PyList_Check(columns) || !PyList_Check(entities) || x_last >= PyList_GET_SIZE(columns) ||
        (count = PyList_GET_SIZE(entities)) > MAX_NEAR)
        goto done;
    if (++SEEN_STAMP == 0) {
        memset(SEEN, 0, sizeof(SEEN));
        SEEN_STAMP = 1;
    }
    for (long long cx = x_first; cx <= x_last; cx++) {
        PyObject *column = PyList_GET_ITEM(columns, (Py_ssize_t)cx);
        if (!PyList_Check(column))
            goto done;
        for (Py_ssize_t j = 0; j < PyList_GET_SIZE(column); j++) {
            PyObject *pair = PyList_GET_ITEM(column, j);
            long long cy;
            if (!PyTuple_Check(pair) || PyTuple_GET_SIZE(pair) != 2 ||
                !PyList_Check(PyTuple_GET_ITEM(pair, 1)))
                goto done;
            if ((st = as_ll(PyTuple_GET_ITEM(pair, 0), &cy)))
                goto done;
            st = 1;
            if (cy < y_first)
                continue;
            if (cy > y_last)
                break;
            PyObject *slots = PyTuple_GET_ITEM(pair, 1);
            for (Py_ssize_t k = 0; k < PyList_GET_SIZE(slots); k++) {
                long long slot, x, y, r;
                if ((st = as_ll(PyList_GET_ITEM(slots, k), &slot)))
                    goto done;
                st = 1;
                if (slot < 0 || slot >= count)
                    goto done;
                if (SEEN[slot] == SEEN_STAMP)
                    continue;
                SEEN[slot] = SEEN_STAMP;
                PyObject *e = PyList_GET_ITEM(entities, (Py_ssize_t)slot);
                if ((st = get_ll(e, STR_X, &x)) || (st = get_ll(e, STR_Y, &y)) ||
                    (st = get_ll(e, STR_RADIUS, &r)))
                    goto done;
                st = 1;
                long long reach = (r + radius) * (r + radius);
                if (reach > INT_MAX32)
                    reach = w32((uint64_t)reach);
                if (guarded_sq(qx - x, qy - y) < reach)
                    NEAR[v->near_count++] = e;
            }
        }
    }
    st = 0;
done:
    Py_DECREF(columns);
    Py_DECREF(entities); /* the index keeps the list, and the list its entities */
    return st;
}

static int is_structure(PyObject *e, int *out)
{
    TRY(get_truth(e, N_building, out));
    if (!*out)
        TRY(get_truth(e, N_crown_tower, out));
    return 0;
}

/* movement.beside_another_building over the battle's live units. */
static int beside(Visit *v, PyObject *e, int *out)
{
    int structure, found = 0;
    long long x, y, radius, best = INT_MAX32, nx = 0, ny = 0, nr = 0;
    *out = 0;
    TRY(is_structure(e, &structure));
    if (!structure)
        return 0;
    TRY(get_ll(e, STR_X, &x));
    TRY(get_ll(e, STR_Y, &y));
    TRY(get_ll(e, STR_RADIUS, &radius));
    for (Py_ssize_t i = 0; i < PyList_GET_SIZE(v->units); i++) {
        PyObject *other = ga(PyList_GET_ITEM(v->units, i), N_entity);
        long long ox, oy, r;
        int st = 0;
        if (!other)
            return -1;
        if (other == e || (st = is_structure(other, &structure)) || !structure) {
            Py_DECREF(other);
            if (st)
                return st;
            continue;
        }
        (void)((st = get_ll(other, STR_X, &ox)) || (st = get_ll(other, STR_Y, &oy)) ||
               (st = get_ll(other, STR_RADIUS, &r)));
        Py_DECREF(other);
        if (st)
            return st;
        long long dx = x - ox, dy = y - oy;
        long long squared = w32((uint64_t)(dx * dx + dy * dy));
        if (squared >= best)
            continue;
        long long reach = w32((uint64_t)(r + 2000));
        if ((uint32_t)squared < (uint32_t)(reach * reach)) {
            best = squared;
            nx = ox;
            ny = oy;
            nr = r;
            found = 1;
        }
    }
    if (found)
        *out = guarded_dist(x - nx, y - ny) - radius - nr < 500;
    return 0;
}

/* movement.collides */
static int collides(Visit *v, PyObject *e, unsigned long long flags, int *out)
{
    long long state;
    int t;
    *out = 0;
    if (flags & F_NO_COLLIDE)
        return 0;
    TRY(get_truth(e, N_attached, &t));
    if (t)
        return 0;
    TRY(get_ll(e, N_state, &state));
    if (state == ST_DASHING || state == ST_JUMPING || state == ST_FOLLOWING_REMOVED)
        return 0;
    if (state < 0)
        return 1;
    if (state == ST_DEPLOYING) {
        TRY(get_truth(e, N_clone, &t));
        if (t)
            return 0;
    }
    TRY(get_truth(e, N_beside_another_building, &t));
    if (t)
        return 0;
    TRY(beside(v, e, &t));
    *out = !t;
    return 0;
}

/* UnitMovementQueries._neighbour_unit: the unit (new reference), or None. */
static PyObject *neighbour_unit(Visit *v, PyObject *e)
{
    PyObject *key = PyLong_FromVoidPtr(e);
    if (!key)
        return NULL;
    PyObject *unit = PyDict_GetItemWithError(v->views, key);
    Py_DECREF(key);
    if (!unit && PyErr_Occurred())
        return NULL;
    if (!unit || unit == Py_None)
        Py_RETURN_NONE;
    Py_INCREF(unit);
    PyObject *kind = ga(unit, N_kind);
    if (!kind) {
        Py_DECREF(unit);
        return NULL;
    }
    int tower = PyUnicode_Check(kind) &&
                (PyUnicode_CompareWithASCIIString(kind, "king") == 0 ||
                 PyUnicode_CompareWithASCIIString(kind, "princess") == 0);
    Py_DECREF(kind);
    if (tower) {
        Py_DECREF(unit);
        Py_RETURN_NONE;
    }
    return unit;
}

static int last_node(Visit *v, long long *out)
{
    if (!v->nodes) {
        *out = v->single;
        return 0;
    }
    TRY(as_ll(PyList_GET_ITEM(v->nodes, v->count - 1), out));
    return *out < 0;
}

/* movement.direction_init */
static int aim(Visit *v)
{
    long long node;
    if (v->count < 1) {
        v->rdx = v->rdy = 0;
        return 0;
    }
    TRY(last_node(v, &node));
    long long row = node / v->width, col = node - row * v->width;
    v->rdx = col * CELL + CELL / 2 - v->x;
    v->rdy = row * CELL + CELL / 2 - v->y;
    normalize2(&v->rdx, &v->rdy, 256);
    return 0;
}

static int water(Visit *v, long long col, long long row, int *out)
{
    long long bits;
    if (col < 0 || row < 0 || col >= v->width || row >= v->height)
        return 1;
    TRY(as_ll(PyList_GET_ITEM(v->bits, (Py_ssize_t)(row * v->width + col)), &bits));
    *out = (int)((bits >> 5) & 1);
    return 0;
}

/* AttackRange.attack_range(unit.target) */
static int attack_range(Visit *v, long long *range)
{
    PyObject *cfg = ga(v->target, N_config), *entry;
    int st;
    if (!cfg)
        return -1;
    if ((entry = sequence_entry(v->target, cfg, &st)))
        st = attack_range_of(v->target, cfg, v->owner, v->reference, entry, v->add_radius,
                             v->closer, ST_MOVING, range);
    Py_XDECREF(entry);
    Py_DECREF(cfg);
    return st;
}

static int reference_position(Visit *v, long long *x, long long *y)
{
    TRY(get_ll(v->ref_entity, STR_X, x));
    return get_ll(v->ref_entity, STR_Y, y);
}

/* reference_endpoint.select_endpoint as UnitMovementQueries.endpoint asks it: water is the
 * avoided rank for a ground unit, the overlay never. -1 when no cell qualifies. */
static int endpoint(Visit *v, long long tcol, long long trow, long long range, long long *packed)
{
    long long tx, ty;
    TRY(reference_position(v, &tx, &ty));
    if (range < 0)
        return 1;
    long long extent = range / CELL + 1;
    long long c0 = tcol - extent > 0 ? tcol - extent : 0;
    long long c1 = tcol + extent < v->width - 1 ? tcol + extent : v->width - 1;
    long long r0 = trow - extent > 0 ? trow - extent : 0;
    long long r1 = trow + extent < v->height - 1 ? trow + extent : v->height - 1;
    int forward = v->x < v->width * (CELL / 2), best_rank = 0;
    long long best = -1, best_distance = INT_MAX32;
    for (long long row = r0; row <= r1; row++) {
        long long cy = row * CELL + CELL / 2, uy = (cy - v->y) * (cy - v->y);
        long long ry = (cy - ty) * (cy - ty);
        if (ry > range * range || (best_rank == 2 && uy >= best_distance))
            continue;
        for (long long step = 0; step <= c1 - c0; step++) {
            long long col = forward ? c0 + step : c1 - step, cx = col * CELL + CELL / 2;
            long long distance = (cx - v->x) * (cx - v->x) + uy;
            if (best_rank == 2 && distance >= best_distance)
                continue;
            if ((cx - tx) * (cx - tx) + ry > range * range)
                continue;
            int wet = 0;
            if (!v->air)
                TRY(water(v, col, row, &wet));
            int rank = wet ? 1 : 2;
            if (rank > best_rank || (rank == best_rank && distance < best_distance)) {
                best = (col << 16) | row;
                best_rank = rank;
                best_distance = distance;
            }
        }
    }
    *packed = best_distance == INT_MAX32 ? -1 : best;
    return 0;
}

/* Whether this side's overlay changed this tick (prepare_route's overlay_changed). */
static int overlay_changed(Visit *v, int *out)
{
    PyObject *globals = ga(v->battle, N_movement_globals), *flags;
    int friendly = 0, st;
    if (!globals)
        return -1;
    st = get_truth(globals, N_friendly_only_occlusions, &friendly);
    Py_DECREF(globals);
    TRY(st);
    OWN(flags, v->grid, N_change_flags);
    if (!PyList_Check(flags) || PyList_GET_SIZE(flags) < 2) {
        Py_DECREF(flags);
        return 1;
    }
    int f0 = PyObject_IsTrue(PyList_GET_ITEM(flags, 0));
    int f1 = PyObject_IsTrue(PyList_GET_ITEM(flags, 1));
    Py_DECREF(flags);
    if (f0 < 0 || f1 < 0)
        return -1;
    *out = friendly ? (v->side == 0 ? f0 : v->side == 1 ? f1 : 0) : (f0 || f1);
    return 0;
}

/* movement.prepare_route */
static int prepare(Visit *v)
{
    long long explicit_x, explicit_y, rx, ry, range, packed;
    TRY(get_ll(v->component, N_explicit_x, &explicit_x));
    TRY(get_ll(v->component, N_explicit_y, &explicit_y));
    if (explicit_x >= 0 && explicit_y >= 0)
        return 1;
    if (!v->has_reference)
        return 0; /* no game mode goal */
    TRY(get_ll(v->target, N_last_reference_x, &rx));
    TRY(get_ll(v->target, N_last_reference_y, &ry));
    TRY(attack_range(v, &range));
    TRY(endpoint(v, floordiv(rx, CELL), floordiv(ry, CELL), range, &packed));
    if (packed < 0)
        return 1;
    long long goal_col = packed >> 16, goal_row = packed & 0xFFFF;
    long long goal = goal_row * v->width + goal_col, first = -1;
    if (v->count >= 1) {
        TRY(as_ll(PyList_GET_ITEM(v->nodes, 0), &first));
        if (first < 0)
            return 1;
        if (first == goal) {
            int changed = 0;
            if (v->air)
                return 0;
            TRY(overlay_changed(v, &changed));
            if (!changed)
                return 0;
        }
    }
    v->leads_away = 0;
    v->new_route = 1;
    if (v->air) {
        Py_CLEAR(v->nodes);
        v->single = goal;
        v->count = 1;
        return aim(v);
    }
    PyObject *found = PyObject_CallFunction(MV_SEARCH, "OLLO", v->unit, goal_col, goal_row,
                                            first == goal ? Py_True : Py_False);
    if (!found)
        return -1;
    if (!PyList_Check(found)) {
        Py_DECREF(found);
        return 1;
    }
    Py_XSETREF(v->nodes, found);
    v->count = PyList_GET_SIZE(found);
    return v->count >= 1 ? aim(v) : 0;
}

/* What avoidance reads of a moving neighbour's unit (a crown tower has none). */
static int neighbour_answers(Visit *v, PyObject *e, int *loading, long long *blend)
{
    PyObject *unit = neighbour_unit(v, e), *part;
    int st = 0;
    *loading = 0;
    *blend = 0;
    if (!unit)
        return -1;
    if (unit != Py_None) {
        part = ga(unit, N_target);
        st = part ? get_truth(part, N_special_load_pending, loading) : -1;
        Py_XDECREF(part);
        if (!st) {
            part = ga(unit, N_movement);
            st = part ? get_ll(part, N_avoidance_blend, blend) : -1;
            Py_XDECREF(part);
        }
    }
    Py_DECREF(unit);
    return st;
}

/* movement.avoidance */
static int avoid(Visit *v)
{
    if (v->flags & (F_NO_PHYSICAL | F_OBSTACLE))
        return 0;
    TRY(near_query(v, v->x + v->dir_x, v->y + v->dir_y, v->radius < 500 ? v->radius : 500));
    long long last_side = 1, blocker_side = 1, obstacles = 0, blockers = 0;
    for (Py_ssize_t i = 0; i < v->near_count; i++) {
        PyObject *o = NEAR[i];
        long long oz, state, ox, oy, dx, dy, radius, other_blend;
        unsigned long long flags, targetable;
        int t, loading;
        if (o == v->owner)
            continue;
        TRY(z_total(o, &oz));
        if ((v->z > 0) == (oz < 1))
            continue;
        /* avoidable(other, entities) */
        TRY(get_ll(o, N_state, &state));
        if (state == ST_FOLLOWING_REMOVED || state == ST_FOLLOWING_REMOVED_BUILDING)
            continue;
        TRY(entity_flags(o, &flags));
        if (flags & F_NO_AVOID)
            continue;
        TRY(collides(v, o, flags, &t));
        if (!t || (flags & F_NO_PHYSICAL))
            continue;
        TRY(get_ll(o, STR_X, &ox));
        TRY(get_ll(o, STR_Y, &oy));
        long long cross = v->dir_x * (v->y - oy) + v->dir_y * (ox - v->x);
        TRY(get_truth(o, N_movement_active, &t));
        if (t && !(flags & F_OBSTACLE)) {
            TRY(get_ll(o, N_dir_x, &dx));
            TRY(get_ll(o, N_dir_y, &dy));
            TRY(get_bits(o, N_targetable, &targetable));
            TRY(neighbour_answers(v, o, &loading, &other_blend));
            long long dot = dx * v->dir_x + dy * v->dir_y;
            if ((targetable & 1) &&
                (state == ST_CLONE_SETUP || state == ST_STANDING || state == ST_ATTACKING ||
                 state == ST_CASTING || loading))
                dot = 0;
            /* A complete charge passes lighter bodies: charges are left to Python. */
            if (dot > 0)
                continue;
            blockers++;
            blocker_side = other_blend != 0 ? other_blend > 0 : cross < 0;
            continue;
        }
        if (v->count >= 2) {
            long long node;
            TRY(last_node(v, &node));
            long long row = node / v->width;
            long long wx = (node - row * v->width) * CELL + CELL / 2, wy = row * CELL + CELL / 2;
            TRY(get_ll(o, STR_RADIUS, &radius));
            if (guarded_sq(wx - ox, wy - oy) < radius * radius)
                v->count--;
        }
        obstacles++;
        last_side = cross < 0;
    }
    if (obstacles + blockers <= 0)
        return 0;
    long long chosen = obstacles > 0 ? last_side : blocker_side;
    if (v->blend == 0) {
        v->blend = chosen ? 200 : -200;
    } else if (obstacles >= 1) {
        v->blend += last_side ? 20 : -20;
        v->blend = v->blend > 200 ? 200 : v->blend < -200 ? -200 : v->blend;
    }
    return 0;
}

/* AlignedStaticCheck.answer over the bodies within 1000 */
static int aligned_statics(Visit *v, int *out)
{
    int matches = 0, t;
    *out = 0;
    TRY(near_query(v, v->x, v->y, 1000));
    for (Py_ssize_t i = 0; i < v->near_count; i++) {
        PyObject *o = NEAR[i];
        long long oz, ox, oy;
        if (o == v->owner)
            continue;
        TRY(z_total(o, &oz));
        if ((v->z > 0) == (oz < 1))
            continue;
        TRY(get_truth(o, N_movement_component, &t));
        if (t)
            continue;
        TRY(get_ll(o, STR_X, &ox));
        TRY(get_ll(o, STR_Y, &oy));
        if ((ox == v->x || oy == v->y) && matches++ > 0) {
            *out = 1;
            return 0;
        }
    }
    return 0;
}

/* movement.push_pass */
static int push(Visit *v)
{
    int t, statics = 0;
    if (v->radius == 0)
        return 0;
    TRY(collides(v, v->owner, v->flags, &t));
    if (!t || (v->flags & (F_NO_PHYSICAL | F_OBSTACLE)))
        return 0;
    TRY(near_query(v, v->x, v->y, v->radius + 20));
    long long static_term = v->radius < 500 ? v->radius : 500;
    for (Py_ssize_t i = 0; i < v->near_count; i++) {
        PyObject *o = NEAR[i];
        long long oz, mass, side, radius, ox, oy;
        unsigned long long flags;
        int mover;
        if (o == v->owner)
            continue;
        TRY(z_total(o, &oz));
        if ((v->z > 0) == (oz < 1))
            continue;
        TRY(entity_flags(o, &flags));
        TRY(collides(v, o, flags, &t));
        if (!t || (flags & F_NO_PHYSICAL))
            continue;
        TRY(get_truth(o, N_alive, &t));
        if (!t)
            continue;
        TRY(get_ll(o, N_mass, &mass));
        TRY(get_ll(o, STR_SIDE, &side));
        unsigned long long refuses = side != v->side ? F_NO_ENEMY_PUSH : F_NO_ALLY_PUSH;
        if (v->flags & refuses)
            continue;
        if (flags & refuses)
            mass = -1;
        TRY(get_truth(o, N_movement_component, &mover));
        statics += !mover;
        TRY(get_ll(o, STR_RADIUS, &radius));
        TRY(get_ll(o, STR_X, &ox));
        TRY(get_ll(o, STR_Y, &oy));
        long long dx = v->x - ox, dy = v->y - oy;
        long long reach = radius + (mover ? v->radius : static_term);
        if (llabs(dx) > reach || llabs(dy) > reach)
            continue;
        long long squared = dx * dx + dy * dy;
        if (squared == 0) {
            dy = v->side == 0 ? -1 : 1;
            squared = 1;
        }
        if (squared > reach * reach)
            continue;
        long long distance = isqrt_ll(squared), safe = distance > 1 ? distance : 1;
        long long magnitude = reach - distance;
        magnitude = magnitude > 300 ? 300 : magnitude < 0 ? 0 : magnitude;
        if (mass != -1)
            magnitude = div0(magnitude * mass, v->mass);
        magnitude = (magnitude < 299 ? magnitude : 299) + 1;
        v->push_x += magnitude * dx / safe;
        v->push_y += magnitude * dy / safe;
        v->push_count++;
    }
    if (statics > 0) {
        TRY(aligned_statics(v, &t));
        if (t && !(v->push_x != 0 && v->push_y != 0)) {
            if (v->push_x != 0)
                v->push_y = v->push_x;
            else
                v->push_x = v->push_y;
        }
    }
    return 0;
}

/* grid_move's tiles_block for a body that is not in SPAWN_PATHFIND. */
static int blocked(Visit *v, long long col, long long row, int water_applies, int *out)
{
    *out = 0;
    return water_applies ? water(v, col, row, out) : 0;
}

/* movement.grid_move(grid, [v->x, v->y], dx, dy, owner, stuck) */
static int grid_move(Visit *v, long long dx, long long dy, int stuck)
{
    int wet = stuck, wall;
    long long cx = v->x / CELL, cy = v->y / CELL;
    long long off_x = v->x - cx * CELL, off_y = v->y - cy * CELL;
    long long nx = v->x + dx, ny = v->y + dy;
    if (v->type == 5 && !stuck)
        wet = v->state == ST_DEPLOYING && !v->air;
    if (dx > 0 && off_x + dx >= CELL) {
        wall = v->width <= cx + 1 || v->height <= cy;
        if (!wall)
            TRY(blocked(v, cx + 1, cy, wet, &wall));
        if (wall)
            nx = cx * CELL + CELL - 1;
    } else if (dx < 0 && off_x + dx < 0) {
        wall = cx < 1 || v->width < cx || v->height <= cy;
        if (!wall)
            TRY(blocked(v, cx - 1, cy, wet, &wall));
        if (wall)
            nx = cx * CELL;
    }
    if (dy > 0 && off_y + dy >= CELL) {
        wall = v->width <= cx || v->height <= cy + 1;
        if (!wall)
            TRY(blocked(v, cx, cy + 1, wet, &wall));
        if (wall)
            ny = cy * CELL + CELL - 1;
    } else if (dy < 0 && off_y + dy < 0) {
        wall = cy < 1 || v->width <= cx || v->height < cy;
        if (!wall)
            TRY(blocked(v, cx, cy - 1, wet, &wall));
        if (wall)
            ny = cy * CELL;
    }
    if (nx < 0 || ny < 0 || nx > SAFE_LIMIT || ny > SAFE_LIMIT)
        return 1;
    v->x = nx;
    v->y = ny;
    return 0;
}

/* movement.displacement */
static int displace(Visit *v, long long tx, long long ty, long long budget, int update_facing)
{
    long long dx = tx - v->x, dy = ty - v->y;
    long long distance = guarded_dist(dx, dy), safe = distance > 1 ? distance : 1;
    long long step = budget < safe ? budget : safe;
    if (step > 250)
        step = 250;
    long long px = dx * 256 / safe * step / 256, py = dy * 256 / safe * step / 256;
    if (update_facing) {
        long long fx = dx, fy = dy;
        if (normalize2(&fx, &fy, 256) != 0) {
            v->dir_x = fx;
            v->dir_y = fy;
        }
    }
    if (v->blend != 0) {
        long long blend = v->blend > 256 ? 256 : v->blend < -256 ? -256 : v->blend;
        long long forward = 256 - llabs(blend);
        v->work_x = floordiv(forward * px, 256) + floordiv(blend * py, 256);
        v->work_y = floordiv(forward * py, 256) + floordiv(-(px * blend), 256);
        normalize2(&v->work_x, &v->work_y, step);
        px = v->work_x;
        py = v->work_y;
    }
    int stuck = 0;
    if (v->push_count >= 1) {
        v->work_x = v->push_x / v->push_count;
        v->work_y = v->push_y / v->push_count;
        if (v->unclamped == 0 && guarded_sq(v->work_x, v->work_y) >= 22501)
            normalize2(&v->work_x, &v->work_y, 150);
        stuck = v->stuck != 0;
        px += v->work_x;
        py += v->work_y;
        v->push_x = v->push_y = v->push_count = v->stuck = v->unclamped = 0;
    } else if (v->stuck != 0) {
        stuck = 1;
        v->stuck = 0;
    }
    TRY(grid_move(v, px, py, stuck));
    v->reached = v->rdx * (tx - v->x) / 256 + v->rdy * (ty - v->y) / 256 <= 1000;
    return 0;
}

/* movement.select_waypoint; direct: the row flies straight at its reference. */
static int waypoint(Visit *v, int direct, long long *x, long long *y)
{
    int special = direct && v->has_reference;
    if (!special && v->count == 0 && v->has_reference) {
        int inside;
        /* The test reads the owner's live position, which this visit has not written. */
        if (v->x != v->x0 || v->y != v->y0)
            return 1;
        TRY(in_range_of(v->target, v->reference, 0, v->add_radius, v->closer, ST_MOVING, &inside));
        special = !inside;
    }
    if (special) {
        long long rx, ry, range;
        TRY(reference_position(v, &rx, &ry));
        TRY(attack_range(v, &range));
        long long wx = v->x - rx, wy = v->y - ry;
        if (guarded_dist(wx, wy) == 0)
            wy = 1;
        normalize2(&wx, &wy, range);
        *x = rx + wx;
        *y = ry + wy;
        return 0;
    }
    if (v->count == 0) {
        *x = v->x;
        *y = v->y;
        return 0;
    }
    long long node;
    TRY(last_node(v, &node));
    long long row = node / v->width;
    *x = (node - row * v->width) * CELL + CELL / 2;
    *y = row * CELL + CELL / 2;
    return 0;
}

/* Whether cross_water_by_jumping would start a jump (which Python then runs). */
static int would_jump(Visit *v, int *out)
{
    long long node;
    *out = 0;
    if (!v->jump || v->count < 2)
        return 0;
    TRY(last_node(v, &node));
    return water(v, node % v->width, node / v->width, out);
}

/* Whether Unit.status_multiplier has nothing to refresh and answers 1.0. */
static int unbuffed(PyObject *unit, int *out)
{
    long long until;
    PyObject *value = ga(unit, N_status_buffs);
    *out = 0;
    if (!value)
        return -1;
    int empty = PyDict_Check(value) && PyDict_GET_SIZE(value) == 0;
    Py_DECREF(value);
    if (!empty)
        return 0;
    TRY(get_ll(unit, N_slow_until_ms, &until));
    if (until != 0)
        return 0;
    for (int i = 0; i < 2; i++) {
        OWN(value, unit, i ? N_hit_speed_multiplier : N_slow_multiplier);
        int neutral = PyFloat_CheckExact(value) && PyFloat_AS_DOUBLE(value) == 1.0;
        Py_DECREF(value);
        if (!neutral)
            return 0;
    }
    *out = 1;
    return 0;
}

/* UnitMovementQueries.speed_budget for a MOVING unit without a charge */
static int speed_budget(Visit *v, long long *out)
{
    long long until, speed = 0;
    int neutral;
    *out = 0;
    TRY(get_ll(v->unit, N_ability_until_ms, &until));
    if (until > v->time_ms) {
        *out = 1200;
        return 0;
    }
    TRY(get_ll(v->unit, N_stun_until_ms, &until));
    if (until > v->time_ms)
        return 0;
    if (!(v->targeting_on && (v->windup > 0 || v->resume_delay > 0 || v->special_load)) &&
        v->block_ms <= 0)
        TRY(get_ll(v->speed_config, N_speed, &speed));
    TRY(unbuffed(v->unit, &neutral));
    if (!neutral) {
        PyObject *value = PyObject_CallMethodNoArgs(v->unit, N_status_multiplier);
        if (!value)
            return -1;
        double multiplier = PyFloat_AsDouble(value);
        Py_DECREF(value);
        if (multiplier == -1.0 && PyErr_Occurred())
            return -1;
        if (multiplier != 1.0)
            speed = floordiv(speed * (long long)nearbyint(multiplier * 100), 100);
    }
    *out = speed;
    return 0;
}

static int set_ll(PyObject *obj, PyObject *name, long long value)
{
    PyObject *number = PyLong_FromLongLong(value);
    if (!number)
        return -1;
    int st = PyObject_SetAttr(obj, name, number);
    Py_DECREF(number);
    return st;
}

#define PUT(obj, name, now, before)                                \
    do {                                                           \
        if ((now) != (before) && set_ll((obj), (name), (now)) < 0) \
            return -1;                                             \
    } while (0)

/* Writes the visit's results; only errors (-1) from here on. */
static int commit(Visit *v)
{
    PyObject *c = v->component, *o = v->owner;
    PUT(o, STR_X, v->x, v->x0);
    PUT(o, STR_Y, v->y, v->y0);
    PUT(o, N_dir_x, v->dir_x, v->dir_x0);
    PUT(o, N_dir_y, v->dir_y, v->dir_y0);
    PUT(c, N_avoidance_blend, v->blend, v->blend0);
    PUT(c, N_waypoint_reached, v->reached, v->reached0);
    PUT(c, N_move_time_ms, v->move_time, v->move_time0);
    PUT(c, N_move_time_ms_copy, v->move_copy, v->move_copy0);
    PUT(c, N_route_dir_x, v->rdx, v->rdx0);
    PUT(c, N_route_dir_y, v->rdy, v->rdy0);
    PUT(c, N_route_leads_away, v->leads_away, v->leads0);
    if ((v->pushed_before || v->push_x || v->push_y || v->push_count || v->stuck ||
         v->unclamped) &&
        (set_ll(c, N_push_x, v->push_x) < 0 || set_ll(c, N_push_y, v->push_y) < 0 ||
         set_ll(c, N_push_count, v->push_count) < 0 || set_ll(c, N_push_stuck, v->stuck) < 0 ||
         set_ll(c, N_push_unclamped, v->unclamped) < 0))
        return -1;
    const long long work[2] = {v->work_x, v->work_y};
    for (int i = 0; i < 2; i++) {
        PyObject *number = PyLong_FromLongLong(work[i]);
        if (!number || PyList_SetItem(v->work, i, number) < 0)
            return -1;
    }
    if (v->new_route) {
        PyObject *nodes = v->nodes ? PyList_GetSlice(v->nodes, 0, v->count) : PyList_New(0);
        if (nodes && !v->nodes && v->count) {
            PyObject *number = PyLong_FromLongLong(v->single);
            if (!number || PyList_Append(nodes, number) < 0)
                Py_CLEAR(nodes);
            Py_XDECREF(number);
        }
        PyObject *route = nodes ? PyObject_CallNoArgs(MV_ROUTE) : NULL;
        int st = route ? PyObject_SetAttr(route, N__nodes, nodes) : -1;
        if (!st)
            st = PyObject_SetAttr(c, N_route, route);
        Py_XDECREF(route);
        Py_XDECREF(nodes);
        return st;
    }
    if (v->count != v->count0)
        return PyList_SetSlice(v->nodes, v->count, v->count0, NULL);
    return 0;
}

static int visit_load(Visit *v, PyObject *battle, PyObject *unit, PyObject *o)
{
    long long charge, flight;
    v->battle = battle;
    v->unit = unit;
    v->owner = o;
    OWN(v->component, unit, N_movement);
    OWN(v->queries, unit, N_movement_queries);
    if ((PyObject *)Py_TYPE(v->queries) != MV_QUERIES)
        return 1;
    PyObject *c = v->component;
    TRY(get_ll(c, N_charge_progress, &charge));
    TRY(get_ll(c, N_pushback_in_flight, &flight));
    if (charge != -1 || flight != 0)
        return 1;
    OWN(v->target, unit, N_target);
    OWN(v->speed_config, unit, N_speed_config);
    OWN(v->grid, battle, N_grid);
    OWN(v->index, battle, N_index);
    OWN(v->units, battle, N_units);
    OWN(v->views, battle, N_views);
    if (!PyList_Check(v->units) || !PyDict_Check(v->views))
        return 1;
    TRY(get_ll(battle, N_time_ms, &v->time_ms));
    TRY(entity_flags(o, &v->flags));
    TRY(get_ll(o, STR_SIDE, &v->side));
    TRY(get_ll(o, STR_TYPE, &v->type));
    TRY(get_ll(o, STR_X, &v->x));
    TRY(get_ll(o, STR_Y, &v->y));
    TRY(get_ll(o, N_dir_x, &v->dir_x));
    TRY(get_ll(o, N_dir_y, &v->dir_y));
    TRY(z_total(o, &v->z));
    TRY(get_ll(o, STR_RADIUS, &v->radius));
    TRY(get_ll(o, N_mass, &v->mass));
    TRY(get_ll(o, N_block_countdown_ms, &v->block_ms));
    TRY(get_truth(o, N_air, &v->air));
    if (v->x < 0 || v->y < 0)
        return 1;
    TRY(get_ll(c, N_avoidance_blend, &v->blend));
    TRY(get_ll(c, N_waypoint_reached, &v->reached));
    TRY(get_ll(c, N_move_time_ms, &v->move_time));
    TRY(get_ll(c, N_move_time_ms_copy, &v->move_copy));
    TRY(get_ll(c, N_route_dir_x, &v->rdx));
    TRY(get_ll(c, N_route_dir_y, &v->rdy));
    TRY(get_ll(c, N_route_leads_away, &v->leads_away));
    TRY(get_ll(c, N_push_x, &v->push_x));
    TRY(get_ll(c, N_push_y, &v->push_y));
    TRY(get_ll(c, N_push_count, &v->push_count));
    TRY(get_ll(c, N_push_stuck, &v->stuck));
    TRY(get_ll(c, N_push_unclamped, &v->unclamped));
    v->pushed_before = v->push_x || v->push_y || v->push_count || v->stuck || v->unclamped;
    v->x0 = v->x;
    v->y0 = v->y;
    v->dir_x0 = v->dir_x;
    v->dir_y0 = v->dir_y;
    v->blend0 = v->blend;
    v->reached0 = v->reached;
    v->move_time0 = v->move_time;
    v->move_copy0 = v->move_copy;
    v->rdx0 = v->rdx;
    v->rdy0 = v->rdy;
    v->leads0 = v->leads_away;
    OWN(v->work, c, N_work_vector);
    if (!PyList_Check(v->work) || PyList_GET_SIZE(v->work) != 2)
        return 1;
    TRY(as_ll(PyList_GET_ITEM(v->work, 0), &v->work_x));
    TRY(as_ll(PyList_GET_ITEM(v->work, 1), &v->work_y));
    PyObject *holder;
    OWN(holder, c, N_route);
    v->nodes = ga(holder, N__nodes);
    Py_DECREF(holder);
    if (!v->nodes)
        return -1;
    if (!PyList_Check(v->nodes))
        return 1;
    v->count = v->count0 = PyList_GET_SIZE(v->nodes);
    TRY(get_ll(v->grid, N_width, &v->width));
    TRY(get_ll(v->grid, N_height, &v->height));
    OWN(holder, v->grid, N_tile_map);
    v->bits = ga(holder, N__bits);
    Py_DECREF(holder);
    if (!v->bits)
        return -1;
    if (!PyList_Check(v->bits) || v->width < 1 || v->height < 1 ||
        PyList_GET_SIZE(v->bits) != v->width * v->height)
        return 1;
    TRY(get_truth(v->target, N_targeting_component_active, &v->targeting_on));
    TRY(get_ll(v->target, N_dash_windup_ms, &v->windup));
    TRY(get_ll(v->target, N_resume_delay_ms, &v->resume_delay));
    return get_truth(v->target, N_special_load_pending, &v->special_load);
}

/* MovementGates.push_gate for the states handled here (none is in PUSH_GATE_MASK). */
static int push_open(const Visit *v)
{
    return !(v->targeting_on && v->windup > 0) && !(v->flags & F_NO_COLLIDE) && v->block_ms <= 0;
}

/* route_follow from the speed budget on, for a MOVING unit */
static int walk(Visit *v, int direct)
{
    long long speed, wx, wy;
    TRY(speed_budget(v, &speed));
    int facing = !(v->targeting_on && v->windup > 0) && v->block_ms < 1;
    v->move_copy = v->move_time;
    if (speed >= 1)
        v->move_time += 50;
    if (v->count == 0) {
        TRY(waypoint(v, direct, &wx, &wy));
        v->work_x = wx;
        v->work_y = wy;
        return displace(v, wx, wy, speed, facing);
    }
    if (speed < -249)
        return 0;
    long long limit = speed / 250, remaining = speed;
    for (long long iteration = 0;; iteration++) {
        int jump;
        TRY(waypoint(v, direct, &wx, &wy));
        v->work_x = wx;
        v->work_y = wy;
        TRY(displace(v, wx, wy, speed > 249 && remaining > 250 ? 250 : remaining, facing));
        TRY(would_jump(v, &jump));
        if (jump)
            return 1;
        if (v->reached != 0) {
            v->count--;
            TRY(aim(v));
        }
        if (iteration >= limit || v->count == 0)
            return 0;
        remaining -= 250;
    }
}

static int visit_moving(Visit *v)
{
    long long value, flying;
    int t, direct;
    TRY(get_truth(v->config, N_row_columns, &t));
    if (t)
        return 1;
    TRY(get_ll(v->component, N_block_countdown, &value));
    if (value >= 1)
        return 1;
    TRY(get_ll(v->config, N_stop_movement_after_ms, &value));
    if (value >= 1 || (v->flags & (F_NO_MOVE | F_NO_MOVE_ATTRACT)))
        return 1;
    TRY(get_ll(v->config, N_flying_height, &flying));
    TRY(get_truth(v->config, N_fly_direct_paths, &direct));
    direct = direct && flying > 0;
    TRY(get_truth(v->config, N_jump_enabled, &v->jump));
    OWN(v->reference, v->target, N_reference);
    v->has_reference = v->reference != Py_None;
    if (v->has_reference)
        OWN(v->ref_entity, v->reference, N_entity);
    if (v->dir_x == 0 && v->dir_y == 0)
        v->dir_y = v->side == 0 ? 256 : -256;
    TRY(prepare(v));
    /* MovementGates.avoidance_gate (MOVING is not in its mask) */
    if (!(v->flags & F_NO_AVOID) && !(v->targeting_on && (v->special_load || v->windup > 0)) &&
        v->block_ms < 1)
        TRY(avoid(v));
    v->blend = v->blend >= 1 ? (v->blend > 10 ? v->blend : 10) - 10
                             : (v->blend < -10 ? v->blend : -10) + 10;
    if (push_open(v))
        TRY(push(v));
    return walk(v, direct);
}

static int visit_body(Visit *v)
{
    if (v->state == ST_MOVING)
        return visit_moving(v);
    if (v->state == ST_DEPLOYING) {
        TRY(push(v));
        return displace(v, v->x, v->y, 0, 0);
    }
    /* ATTACKING or STANDING: the push alone */
    if (!push_open(v))
        return 0;
    TRY(push(v));
    if (v->push_count > 0) {
        TRY(displace(v, v->x, v->y, 0, 0));
        v->reached = v->reached0;
    }
    return 0;
}

/* movement_visit(battle, unit, entity, add_radius, closer) -> True when the visit is done,
 * False (nothing changed) to run the Python one. add_radius and closer as in
 * reference_in_range. */
static PyObject *movement_visit(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    Visit v;
    int st, active;
    if (nargs != 5 || !MV_SEARCH) {
        PyErr_SetString(PyExc_TypeError, "movement_visit: 5 arguments, after movement_setup");
        return NULL;
    }
    memset(&v, 0, sizeof(v));
    PyObject *entity = args[2];
    if (!(v.config = ga(args[1], N_movement_config)))
        return NULL;
    if (v.config == Py_None) {
        Py_DECREF(v.config);
        Py_RETURN_TRUE;
    }
    v.add_radius = PyObject_IsTrue(args[3]);
    st = v.add_radius < 0 ? -1 : as_ll(args[4], &v.closer);
    if (!st)
        st = get_ll(entity, N_state, &v.state);
    if (!st && (v.state == ST_ATTACKING || v.state == ST_STANDING)) {
        unsigned long long flags = 0;
        if (!(st = get_truth(entity, N_movement_active, &active)) &&
            !(st = entity_flags(entity, &flags)) && (!active || (flags & F_NO_MOVE))) {
            Py_DECREF(v.config);
            Py_RETURN_TRUE;
        }
    } else if (!st && v.state != ST_MOVING && v.state != ST_DEPLOYING) {
        st = 1;
    }
    if (!st && !(st = visit_load(&v, args[0], args[1], entity)) && !(st = visit_body(&v)))
        st = commit(&v);
    visit_clear(&v);
    if (st < 0)
        return NULL;
    return PyBool_FromLong(st == 0);
}

typedef struct {
    const char *name;
    unsigned long long *bit;
} FlagBit;

/* Reads the named bits of an EntityFlags table. */
static int read_flag_bits(PyObject *flags, const FlagBit *bits, size_t count)
{
    for (size_t i = 0; i < count; i++) {
        PyObject *value = PyObject_GetAttrString(flags, bits[i].name);
        if (!value)
            return -1;
        *bits[i].bit = PyLong_AsUnsignedLongLong(value);
        Py_DECREF(value);
        if (PyErr_Occurred())
            return -1;
    }
    return 0;
}

/* movement_setup(default_flags, queries_type, route_type, searched_route) */
static PyObject *movement_setup(PyObject *self, PyObject *args)
{
    PyObject *flags, *queries, *route, *search;
    if (!PyArg_ParseTuple(args, "OOOO", &flags, &queries, &route, &search))
        return NULL;
    const FlagBit bits[] = {{"dashing", &F_DASHING},
                            {"no_move", &F_NO_MOVE},
                            {"no_move_allow_attract", &F_NO_MOVE_ATTRACT},
                            {"no_checkcollisions", &F_NO_COLLIDE},
                            {"no_checkavoidance", &F_NO_AVOID},
                            {"disable_physical_interactions_with_objects", &F_NO_PHYSICAL},
                            {"avoidance_as_obstacle", &F_OBSTACLE},
                            {"no_pushed_by_enemy", &F_NO_ENEMY_PUSH},
                            {"no_pushed_by_ally", &F_NO_ALLY_PUSH}};
    if (read_flag_bits(flags, bits, sizeof(bits) / sizeof(bits[0])) < 0)
        return NULL;
    Py_XSETREF(MV_FLAGS, Py_NewRef(flags));
    Py_XSETREF(MV_QUERIES, Py_NewRef(queries));
    Py_XSETREF(MV_ROUTE, Py_NewRef(route));
    Py_XSETREF(MV_SEARCH, Py_NewRef(search));
    Py_RETURN_NONE;
}

/* ------------------------------------------------------------------------------------
 * Targeting visit (ABI 4): one whole Battle._targeting_visit, on the same terms as the
 * movement visit: locals first, every write at the end, False (nothing changed) to run
 * the Python visit. Mirrors targeting.TargetingVisit, candidate_selector_select,
 * reference_setter_set, AttackTimerAdvance, SightRange, SelectionChain and the standard
 * answers of TargetingQueries (no buff component, ability or targetless attack).
 * Left to Python: the tick a hit lands (so every hit is dealt in Python), a stun, a lost
 * or expired reference that is cleared, dash and special-attack rows, resume, hold and
 * block delays and the rarer states.
 * Nothing here calls a Python function that changes state, so the validator and the
 * selector's scan may read the live component: no column they read is one this changes.
 * ------------------------------------------------------------------------------------ */

#define TARGETING_NAMES(X) \
    X(selection) X(underground) X(_dash_movement) X(_dasher) X(_starting_attack) X(_turn) \
    X(outcome) X(selection_done) X(selection_result) X(validator_queries) X(rules) X(seed) \
    X(default_selection_queries) X(registered_towers) X(carries_deprioritizing_buff) \
    X(resume_requested) X(route_preparation_requested) X(route_preparer) X(globals) X(name) \
    X(attack_timers_held) X(attack_multiplier) X(delay) X(dash_immune_ms) \
    X(attack_sequence_times) X(attack_sequence_length) X(jump_height) X(dash_min_range) \
    X(dash_landing_time) X(dash_immune_to_damage_time) X(dashing_pushback) \
    X(special_charge_time) X(hit_speed) X(load_time) X(burst_delay) X(burst) \
    X(burst_affect_animation) X(sight_range) X(sight_range_override) X(hit_speed_multiplier) \
    X(attack_start_delay) X(reselects_every_visit) X(load_after_retarget) X(load_first_hit) \
    X(has_on_starting_attack_action) X(override_attack_finish_time) X(attack_finish_time) \
    X(keep_target_with_pending_damage) X(range_extension_to_keep_target) \
    X(attack_finish_time_ms) X(preserve_target_if_hit_started) \
    X(current_target_ignores_pending_damage) X(compare_using_hit_started) \
    X(attack_block_timer_ms) X(visit_suspended) X(visit_hold_ms) X(target_locking_buffs) \
    X(reference_listener) X(previous_reference) X(kept_by_pending_damage_check) \
    X(x_position_based_tower_targeting) X(alternate_seed_active) X(suppress_tower_seed) \
    X(alternate_goal_mode) X(special_objects_active) X(plugin_override) \
    X(next_attack_sequence_step)
TARGETING_NAMES(DECLARE_NAME)

/* The component's columns a visit changes: T_<name> indexes TV_COLUMNS, v->now and v->was. */
#define TARGETING_COLUMNS(I, B) \
    I(load_timer_ms) I(retarget_cooldown_ms) I(last_reference_x) I(last_reference_y) \
    I(last_reference_z) I(attack_timer_ms) I(burst_progress_ms) I(target_lost_timer_ms) \
    I(resume_delay_elapsed_ms) I(burst_delay_timer_ms) I(attack_start_delay_ms) \
    I(special_charge_timer_ms) I(special_load_timer_ms) I(attack_sequence_index) \
    B(skip_selection_next_visit) B(hit_started) B(charge_strike) B(instant_hit) \
    B(attack_time_rounded_up) B(attack_resume_flag) B(hit_in_progress) \
    B(hit_in_progress_without_reference)
#define COLUMN_INDEX(n) T_##n,
#define COLUMN_INT(n) {#n, 0},
#define COLUMN_BOOL(n) {#n, 1},
enum { TARGETING_COLUMNS(COLUMN_INDEX, COLUMN_INDEX) T_COUNT };
static const struct {
    const char *name;
    int is_bool;
} TV_COLUMNS[] = {TARGETING_COLUMNS(COLUMN_INT, COLUMN_BOOL)};
static PyObject *TV_NAMES[T_COUNT];
static SlotEntry TV_SITES[T_COUNT];

/* targeting_setup's arguments, and flag bits from DEFAULT_FLAGS. */
static PyObject *TV_VALIDATE, *TV_VALIDATOR_CLASSES, *TV_SEQUENCE_ROWS, *TV_JUMP_HEIGHTS, *TV_CHAIN;
static unsigned long long F_NO_ATTACK, F_LOCK_TARGET, F_IGNORE_EXTENSION, F_UNTARGETABLE;

#define ST_SPAWN_PATHFIND 6
#define ST_INGAME_PATHFIND 7
#define ST_MORPHING 9
#define STEP_MS 50
#define PROJECTILE_KEEP_EXTENSION 500
#define MODE_RECHECK 0
#define MODE_TAKE 1

/* A reference and what the visit reads of its entity. */
typedef struct {
    PyObject *view, *entity; /* owned; view is None (and entity NULL) without a reference */
    long long x, y, radius, type;
} Ref;

typedef struct {
    /* owned */
    PyObject *chain, *t, *globals, *outcome, *vq, *entry, *kept, *index;
    Ref ref, old; /* the reference now, and the one the visit began with */
    Attacker a;   /* a.cfg is the configuration, a.owner the entity */
    /* borrowed */
    PyObject *battle, *unit, *owner;
    long long now[T_COUNT], was[T_COUNT];
    unsigned long long flags;
    long long state, state0, deploy_countdown, hit_speed, load_time, burst_delay;
    long long base_range, minimum, closer, building_extra, crown_extra, seq_mode, seq_index;
    double multiplier;
    int add_radius, mover, selected, resume, prepare, new_reference;
} Aim;

#define N_(column) v->now[T_##column]

static void ref_clear(Ref *r)
{
    Py_CLEAR(r->view);
    Py_CLEAR(r->entity);
}

static void aim_clear(Aim *v)
{
    Py_XDECREF(v->chain);
    Py_XDECREF(v->t);
    Py_XDECREF(v->globals);
    Py_XDECREF(v->outcome);
    Py_XDECREF(v->vq);
    Py_XDECREF(v->entry);
    Py_XDECREF(v->kept);
    Py_XDECREF(v->index);
    ref_clear(&v->ref);
    ref_clear(&v->old);
    attacker_clear(&v->a);
}

/* Reads a view (borrowed) into r, which takes its own references. */
static int ref_load(Ref *r, PyObject *view)
{
    memset(r, 0, sizeof(*r));
    r->view = Py_NewRef(view);
    if (view == Py_None)
        return 0;
    OWN(r->entity, view, N_entity);
    TRY(get_ll(r->entity, STR_X, &r->x));
    TRY(get_ll(r->entity, STR_Y, &r->y));
    TRY(get_ll(r->entity, STR_RADIUS, &r->radius));
    return get_ll(r->entity, STR_TYPE, &r->type);
}

static inline long long floormod(long long a, long long b) { return a - floordiv(a, b) * b; }

static inline long long count_down(long long timer)
{
    return timer > STEP_MS ? timer - STEP_MS : 0;
}

/* Unit._scale_attack_time without a stun */
static long long scaled(const Aim *v, long long base)
{
    if (v->multiplier == 1.0)
        return base;
    return floordiv(base * (long long)nearbyint(v->multiplier * 100), 100);
}

static void clear_attack(Aim *v)
{
    N_(attack_timer_ms) = 0;
    N_(hit_in_progress) = 0;
    N_(hit_in_progress_without_reference) = 0;
    N_(burst_progress_ms) = 0;
    N_(attack_resume_flag) = 0;
    N_(target_lost_timer_ms) = 0;
    N_(resume_delay_elapsed_ms) = 0; /* resume_delay_ms is 0 in every visit taken here */
}

/* RangeTest.reference_in_range(t, r, extension) with r the component's reference */
static int within(const Aim *v, const Ref *r, long long extension)
{
    long long range = v->base_range;
    if (r->type == TYPE_CONTACT)
        range = CONTACT_RANGE;
    else if (v->closer != 0 && v->mover && v->seq_mode != 0 && v->state == ST_MOVING)
        range -= v->closer;
    long long reach = r->radius + range + extension, inner = r->radius + v->minimum;
    long long squared = squared_distance(r->x, r->y, v->a.ox, v->a.oy);
    return squared <= w32((uint64_t)(reach * reach)) &&
           (v->minimum < 1 || squared >= w32((uint64_t)(inner * inner)));
}

/* SelectionChain.validate(view, mode): the validator's answer, a new reference in *out */
static int validated(Aim *v, PyObject *view, long long mode, PyObject **out)
{
    Target g;
    memset(&g, 0, sizeof(g));
    *out = NULL;
    int st = target_load(&g, view);
    if (!st)
        st = c_validate(&v->a, &g, mode, out);
    target_clear(&g);
    if (st > 0) {
        *out = python_validate(TV_VALIDATE, &v->a, view, mode, v->vq);
        st = *out ? 0 : -1;
    }
    return st;
}

static int valid(Aim *v, PyObject *view, long long mode, int *out)
{
    PyObject *answer;
    TRY(validated(v, view, mode, &answer));
    *out = PyObject_IsTrue(answer);
    Py_DECREF(answer);
    return *out < 0 ? -1 : 0;
}

/* ensure_attack_sequence_config and ensure_dash_row_config: 0 when both leave the config
 * as it is, else 1. */
static int row_columns_settled(Aim *v)
{
    PyObject *cfg = v->a.cfg, *times, *name, *found;
    if (v->seq_mode == 0) {
        OWN(times, cfg, N_attack_sequence_times);
        int empty = PyObject_Not(times);
        Py_DECREF(times);
        if (empty < 0)
            return -1;
        if (empty) {
            OWN(name, v->owner, N_name);
            found = PyDict_GetItemWithError(TV_SEQUENCE_ROWS, name);
            Py_DECREF(name);
            if (!found && PyErr_Occurred())
                return -1;
            if (found != Py_None)
                return 1;
        }
    }
    static PyObject **const DASH[] = {&N_dash_min_range,    &N_dash_max_range,
                                      &N_dash_count,        &N_dash_landing_time,
                                      &N_dash_immune_to_damage_time, &N_dashing_pushback};
    for (size_t i = 0; i < sizeof(DASH) / sizeof(DASH[0]); i++) {
        int set;
        static SlotEntry sites[sizeof(DASH) / sizeof(DASH[0])];
        TRY(get_truth_at(&sites[i], cfg, *DASH[i], &set));
        if (set)
            return 0;
    }
    OWN(name, v->owner, N_name);
    found = PyDict_GetItemWithError(TV_JUMP_HEIGHTS, name);
    Py_DECREF(name);
    if (!found)
        return PyErr_Occurred() ? -1 : 1;
    if (found == Py_None)
        return 1;
    long long row, held;
    TRY(as_ll(found, &row));
    if (row < 0) /* no shipped row: nothing is written */
        return 0;
    TRY(get_ll(cfg, N_jump_height, &held));
    return row != held;
}

/* reference_setter_set(t, view, False, True, False, queries, outcome), view not None */
static int set_reference(Aim *v, PyObject *view)
{
    PyObject *cfg = v->a.cfg, *hook;
    int after, first, starts;
    if (view == v->ref.view) {
        N_(last_reference_x) = v->ref.x;
        N_(last_reference_y) = v->ref.y;
        return 0;
    }
    OWN(hook, v->t, N_reference_listener);
    Py_DECREF(hook);
    if (hook != Py_None)
        return 1;
    ref_clear(&v->ref);
    TRY(ref_load(&v->ref, view));
    v->new_reference = 1;
    Py_XSETREF(v->kept, Py_NewRef(Py_False));
    N_(hit_started) = 0;
    TRY(get_truth(cfg, N_load_after_retarget, &after));
    if (within(v, &v->ref, 0)) {
        if (v->seq_mode != 0 || after) {
            clear_attack(v);
        } else if (N_(attack_timer_ms) >= 1) {
            TRY(get_truth(cfg, N_has_on_starting_attack_action, &starts));
            if (starts)
                return 1;
        }
    } else {
        TRY(get_truth(cfg, N_load_first_hit, &first));
        if (!first && !after) {
            clear_attack(v);
        } else if (N_(attack_timer_ms) != 0) {
            long long into = v->hit_speed == 0 ? N_(attack_timer_ms)
                                               : floormod(N_(attack_timer_ms), v->hit_speed);
            N_(load_timer_ms) = v->load_time - into;
            N_(attack_timer_ms) = 0;
            N_(hit_in_progress) = 0;
            N_(hit_in_progress_without_reference) = 0;
        }
    }
    N_(special_load_timer_ms) = 0; /* special_load_pending is already False */
    if (N_(target_lost_timer_ms) == 0 && v->mover) {
        OWN(hook, v->outcome, N_route_preparer);
        Py_DECREF(hook);
        if (hook != Py_None)
            return 1;
        v->prepare = 1;
    }
    N_(last_reference_x) = v->ref.x;
    N_(last_reference_y) = v->ref.y;
    return 0;
}

/* Calls one of this module's argument-tuple functions; NotImplemented is "fall back". */
static int call_c(PyCFunction fn, PyObject *args, PyObject **out)
{
    *out = args ? fn(NULL, args) : NULL;
    Py_XDECREF(args);
    if (!*out)
        return -1;
    if (*out == Py_NotImplemented) {
        Py_CLEAR(*out);
        return 1;
    }
    return 0;
}

/* SelectionChain.default_target on the path default_target_xpos takes */
static int default_target(Aim *v, PyObject **out)
{
    static PyObject **const SPECIAL[] = {&N_alternate_seed_active, &N_suppress_tower_seed,
                                         &N_alternate_goal_mode, &N_special_objects_active,
                                         &N_plugin_override};
    PyObject *part, *seed, *towers;
    long long lane, delay;
    int flag, st;
    OWN(part, v->chain, N_rules);
    st = get_truth(part, N_x_position_based_tower_targeting, &flag);
    Py_DECREF(part);
    TRY(st);
    if (!flag)
        return 1;
    OWN(part, v->chain, N_default_selection_queries);
    for (size_t i = 0; i < sizeof(SPECIAL) / sizeof(SPECIAL[0]); i++) {
        if (!(st = get_truth(part, *SPECIAL[i], &flag)))
            st = flag;
        if (st)
            break;
    }
    Py_DECREF(part);
    TRY(st);
    TRY(get_ll(v->owner, N_lane, &lane));
    TRY(get_ll(v->owner, N_delay, &delay));
    OWN(seed, v->chain, N_seed);
    towers = ga(v->chain, N_registered_towers);
    if (!towers || !PyList_Check(towers)) {
        st = towers ? 1 : -1;
        Py_XDECREF(towers);
        Py_DECREF(seed);
        return st;
    }
    st = default_target_of(v->t, &v->a, seed, towers, v->a.ox, v->a.oy, lane, delay, TV_VALIDATE,
                           v->vq, out);
    Py_DECREF(seed);
    Py_DECREF(towers);
    return st;
}

/* SelectionChain.candidates and the selector's loop over them, by the index's boxes: the
 * best view or None (a new reference) in *best, 1 to take the separate steps. */
static int nearest(Aim *v, PyObject *views, long long sight, long long extra, PyObject **best)
{
    PyObject *held[64], *carries = NULL;
    Py_ssize_t count, order;
    Lead lead = {INT_MAX32, INT_MAX32, 0};
    int st, crown[64], lead_at = -1;
    TRY(box_near(v->index, v->a.ox, v->a.oy, extra + sight, v->a.owner_team, &count));
    if (count > 64)
        return 1;
    if (count == 0) {
        *best = Py_NewRef(Py_None);
        return 0;
    }
    for (Py_ssize_t i = 0; i < count; i++)
        TRY(get_truth(NEAR[i], N_crown_tower, &crown[i]));
    for (Py_ssize_t i = 0; i < count; i++) {
        PyObject *key = PyLong_FromVoidPtr(NEAR[i]);
        held[i] = key ? PyDict_GetItemWithError(views, key) : NULL;
        Py_XDECREF(key);
        if (!held[i] && PyErr_Occurred())
            return -1;
    }
    for (Py_ssize_t i = 0; i < count; i++)
        Py_XINCREF(held[i]);
    st = (carries = ga(v->chain, N_carries_deprioritizing_buff)) ? 0 : -1;
    /* kings_last: the crown towers come after the others, the last one first */
    for (order = 0; !st && order < 2 * count; order++) {
        Py_ssize_t i = order < count ? order : 2 * count - 1 - order;
        Target g;
        int prio = 0;
        long long reduced = 0, hp = 0;
        if (crown[i] != (order >= count) || !held[i] || held[i] == Py_None)
            continue;
        st = target_load(&g, held[i]);
        if (!st)
            st = scan_one(&v->a, &g, sight, v->minimum, v->building_extra, v->crown_extra, 0, 0,
                          TV_VALIDATE, v->vq, carries, &prio, &reduced, &hp);
        target_clear(&g);
        if (st == 1) {
            if (better(&v->a, &lead, prio, reduced, hp))
                lead_at = (int)i;
            st = 0;
        }
    }
    if (!st)
        *best = Py_NewRef(lead_at < 0 ? Py_None : held[lead_at]);
    for (Py_ssize_t i = 0; i < count; i++)
        Py_XDECREF(held[i]);
    Py_XDECREF(carries);
    return st < 0 ? -1 : st != 0;
}

/* The same by index_views and target_scan. */
static int separately(Aim *v, PyObject *views, long long sight, long long extra, PyObject **best)
{
    PyObject *found, *carries;
    TRY(call_c(index_views,
               Py_BuildValue("(OOLLLL)", v->index, views, v->a.ox, v->a.oy, extra + sight,
                             (long long)v->a.owner_team),
               &found));
    if (!(carries = ga(v->chain, N_carries_deprioritizing_buff))) {
        Py_DECREF(found);
        return -1;
    }
    TRY(call_c(target_scan,
               Py_BuildValue("(ONLLLLOOOON)", v->t, found, sight, v->minimum, v->building_extra,
                             v->crown_extra, Py_False, Py_False, TV_VALIDATE, v->vq, carries),
               best));
    return 0;
}

/* candidate_selector_select(t, False, False, queries, outcome) */
static int select_reference(Aim *v)
{
    PyObject *cfg = v->a.cfg, *views, *best;
    long long locks, sight, length, override = NO_OVERRIDE, radius;
    int leads_away, ok, st;
    if (v->ref.view != Py_None) {
        TRY(get_ll(v->t, N_target_locking_buffs, &locks));
        if (locks > 0)
            return 0;
    }
    if (v->flags & F_LOCK_TARGET)
        return 0;
    /* SightRange.sight_range */
    TRY(get_ll(cfg, N_sight_range, &sight));
    TRY(get_ll(cfg, N_attack_sequence_length, &length));
    if (length >= 2) {
        if (v->seq_index == NO_SEQUENCE_STEP)
            return 1;
        TRY(entry_override(v->entry, N_sight_range_override, &override));
        if (override != NO_OVERRIDE)
            sight = override;
    }
    if (v->add_radius) {
        TRY(get_ll(cfg, STR_RADIUS, &radius));
        sight += radius;
    }
    long long extra = v->crown_extra > v->building_extra ? v->crown_extra : v->building_extra;
    OWN(views, v->chain, N_views);
    if (!PyDict_CheckExact(views)) {
        Py_DECREF(views);
        return 1;
    }
    st = nearest(v, views, sight, extra, &best);
    if (st > 0)
        st = separately(v, views, sight, extra, &best);
    Py_DECREF(views);
    TRY(st);
    if (best == Py_None) {
        if (v->ref.view != Py_None && v->mover) {
            TRY(get_truth(v->t, N_route_leads_away, &leads_away));
            if (leads_away)
                return 1;
        }
        TRY(default_target(v, &best));
        if (best == Py_None)
            return 0; /* no touchdown mode: the reference stays */
        st = valid(v, best, MODE_TAKE, &ok);
        if (st || !ok) {
            Py_DECREF(best);
            return st;
        }
    }
    st = set_reference(v, best);
    Py_DECREF(best);
    return st;
}

/* AttackTimerAdvance.advance */
static int advance(Aim *v)
{
    PyObject *cfg = v->a.cfg;
    long long base = STEP_MS, percent, step;
    int held;
    TRY(get_truth(v->battle, N_attack_timers_held, &held));
    if (held) {
        N_(attack_timer_ms) = 0;
        N_(hit_in_progress_without_reference) = 0;
        N_(attack_time_rounded_up) = 0;
        return 0;
    }
    if (v->seq_index != NO_SEQUENCE_STEP && v->entry != Py_None) {
        TRY(get_ll(v->entry, N_hit_speed_multiplier, &percent));
        base = floordiv(percent, 2);
    }
    step = scaled(v, base);
    if (step < 1) {
        N_(hit_in_progress_without_reference) = 0;
        return 0;
    }
    long long time = N_(attack_timer_ms), hit_speed = v->hit_speed;
    int round_up = N_(charge_strike) || N_(instant_hit);
    if (time == 0 && !round_up) {
        if (N_(attack_start_delay_ms) >= 1) {
            N_(hit_in_progress_without_reference) = 0;
            N_(attack_start_delay_ms) = count_down(N_(attack_start_delay_ms));
            return 0;
        }
        long long load = v->load_time, countdown = N_(load_timer_ms);
        int has_reference = v->ref.view != Py_None;
        if (load <= hit_speed) {
            time = load - countdown;
            N_(load_timer_ms) = load;
            if (time - div0(time, hit_speed) * hit_speed < load)
                N_(hit_in_progress_without_reference) = 0;
            else if (has_reference)
                N_(hit_in_progress_without_reference) = 1;
        } else if (countdown <= hit_speed) {
            if (has_reference)
                N_(hit_in_progress_without_reference) = 1;
            N_(load_timer_ms) = 0;
        } else {
            N_(hit_in_progress_without_reference) = 0;
            return 0;
        }
    }
    if (round_up) {
        N_(charge_strike) = 0;
        N_(instant_hit) = 0;
        N_(attack_time_rounded_up) = 1;
        N_(attack_timer_ms) = hit_speed + div0(time, hit_speed) * hit_speed;
        return 0;
    }
    N_(attack_timer_ms) = time;
    if (N_(burst_progress_ms) != 0) {
        int burst_animation;
        if (N_(burst_progress_ms) >= 1)
            N_(burst_progress_ms) += step;
        TRY(get_truth(cfg, N_burst_affect_animation, &burst_animation));
        if (burst_animation) {
            N_(attack_time_rounded_up) = 0;
            return 0;
        }
    }
    N_(attack_timer_ms) = time + step;
    N_(attack_time_rounded_up) = 0;
    return 0;
}

/* TargetingVisit._attack_reset */
static void attack_reset(Aim *v)
{
    if (N_(burst_delay_timer_ms) != 0)
        return;
    clear_attack(v);
    v->resume = 1;
}

/* TargetingVisit._run_attack_logic and _attack up to a hit (1: Python deals it), without
 * the _tail. *tail is cleared when Python returns without one. */
static int attack(Aim *v, int *tail)
{
    PyObject *cfg = v->a.cfg;
    long long hit_speed = v->hit_speed;
    int flag, by_hit;
    if (v->ref.view == Py_None) {
        if (N_(hit_in_progress_without_reference) || N_(burst_progress_ms) >= 1)
            return 1; /* an attack that goes on without its target */
        if (N_(target_lost_timer_ms) >= 1) {
            long long limit;
            N_(target_lost_timer_ms) += STEP_MS;
            TRY(get_truth(cfg, N_override_attack_finish_time, &flag));
            TRY(flag ? get_ll(cfg, N_attack_finish_time, &limit)
                     : get_ll(v->globals, N_attack_finish_time_ms, &limit));
            if (N_(target_lost_timer_ms) >= limit)
                clear_attack(v);
            return 0;
        }
        TRY(get_truth(cfg, N_is_building, &flag));
        if (!flag)
            attack_reset(v);
        return 0;
    }
    if (hit_speed == 0) {
        *tail = 0;
        return 0;
    }
    if (v->flags & F_NO_ATTACK)
        return 1;
    long long before = N_(attack_timer_ms);
    long long bursts_before =
        v->burst_delay != 0 ? floordiv(N_(burst_progress_ms), v->burst_delay) : 0;
    TRY(get_truth(v->globals, N_compare_using_hit_started, &by_hit));
    int ready = N_(burst_progress_ms) > 0 ||
                (by_hit ? N_(hit_in_progress) : floormod(before, hit_speed) > STEP_MS);
    if (!ready && !within(v, &v->ref, 0)) {
        attack_reset(v);
        return 0;
    }
    if (v->state != ST_ATTACKING && before == 0) {
        /* TargetingConfig.attack_start_delay_at */
        long long length;
        N_(attack_start_delay_ms) = 0;
        TRY(get_ll(cfg, N_attack_sequence_length, &length));
        if (v->seq_index >= 0 && v->seq_index < length && v->entry != Py_None)
            TRY(get_ll(v->entry, N_attack_start_delay, &N_(attack_start_delay_ms)));
    }
    if (v->deploy_countdown <= 0)
        v->state = ST_ATTACKING;
    TRY(advance(v));
    long long time = N_(attack_timer_ms);
    N_(hit_in_progress) = floormod(time, hit_speed) > STEP_MS;
    if (floordiv(time, hit_speed) > floordiv(before, hit_speed) &&
        N_(special_load_timer_ms) == 0)
        return 1;
    if (v->burst_delay >= 1 && floordiv(N_(burst_progress_ms), v->burst_delay) > bursts_before)
        return 1;
    if ((v->seq_mode & ~1LL) == 2) {
        PyObject *at = PyLong_FromLongLong(time), *step;
        if (!at)
            return -1;
        step = PyObject_CallMethodOneArg(v->chain, N_next_attack_sequence_step, at);
        Py_DECREF(at);
        if (!step)
            return -1;
        int st = as_ll(step, &N_(attack_sequence_index));
        Py_DECREF(step);
        return st;
    }
    return 0;
}

/* TargetingVisit._check_reference_still_reachable and _decide_whether_to_keep */
static int keeps_reference(Aim *v, int *out)
{
    long long extension = 0;
    int flag, hit_speed_gate;
    *out = 0;
    if (v->ref.view == Py_None)
        return 0;
    TRY(get_truth(v->a.cfg, N_is_building, &flag));
    if (!flag && !(v->flags & F_IGNORE_EXTENSION))
        TRY(get_ll(v->globals, N_range_extension_to_keep_target, &extension));
    if (!within(v, &v->ref, extension)) {
        TRY(get_truth(v->globals, N_preserve_target_if_hit_started, &flag));
        hit_speed_gate = flag && v->a.has_projectile && v->hit_speed != 0 &&
                         within(v, &v->ref, PROJECTILE_KEEP_EXTENSION) &&
                         floormod(N_(attack_timer_ms), v->hit_speed) > STEP_MS;
        if (!hit_speed_gate)
            return 0;
    }
    TRY(valid(v, v->ref.view, MODE_TAKE, out));
    if (*out || !N_(hit_started))
        return 0;
    TRY(get_truth(v->a.cfg, N_keep_target_with_pending_damage, &flag));
    if (flag)
        TRY(get_truth(v->globals, N_current_target_ignores_pending_damage, &flag));
    if (!flag)
        return 0;
    PyObject *kept;
    TRY(validated(v, v->ref.view, MODE_RECHECK, &kept));
    Py_XSETREF(v->kept, kept);
    *out = PyObject_IsTrue(kept);
    return *out < 0 ? -1 : 0;
}

/* TargetingVisit._reselect without a dash wind-up or an attack block */
static int reselect(Aim *v, int skip)
{
    long long state;
    unsigned long long flags;
    int ok;
    if (v->seq_mode != 0 && v->ref.view != Py_None && N_(attack_timer_ms) >= 1 &&
        !within(v, &v->ref, 0)) {
        TRY(valid(v, v->ref.view, MODE_TAKE, &ok));
        if (ok)
            return 1;
    }
    if (N_(retarget_cooldown_ms) == 0 && N_(target_lost_timer_ms) == 0 &&
        N_(burst_progress_ms) < 1 && !skip) {
        TRY(select_reference(v));
        v->selected = 1;
    }
    if (v->ref.view == Py_None)
        return 0;
    TRY(get_ll(v->ref.entity, N_state, &state));
    TRY(entity_flags(v->ref.entity, &flags));
    return state == ST_INGAME_PATHFIND || (flags & F_UNTARGETABLE) != 0;
}

static int aim_load(Aim *v)
{
    PyObject *t = v->t, *cfg, *part;
    long long value;
    int flag;
    if ((PyObject *)Py_TYPE(v->chain) != TV_CHAIN)
        return 1;
    TRY(get_truth(v->unit, N_underground, &flag));
    if (flag)
        return 1;
    TRY(get_ll(v->unit, N_stun_until_ms, &value));
    long long time_ms;
    TRY(get_ll(v->battle, N_time_ms, &time_ms));
    if (value > time_ms)
        return 1;
    /* columns whose handling stays in Python when set */
    static PyObject **const ZERO[] = {&N_attack_block_timer_ms, &N_resume_delay_ms,
                                      &N_visit_hold_ms,         &N_dash_windup_ms,
                                      &N_special_load_pending,  &N_visit_suspended};
    for (size_t i = 0; i < sizeof(ZERO) / sizeof(ZERO[0]); i++) {
        static SlotEntry sites[sizeof(ZERO) / sizeof(ZERO[0])];
        TRY(get_truth_at(&sites[i], t, *ZERO[i], &flag));
        if (flag)
            return 1;
    }
    for (int i = 0; i < T_COUNT; i++) {
        if (TV_COLUMNS[i].is_bool) {
            TRY(get_truth_at(&TV_SITES[i], t, TV_NAMES[i], &flag));
            v->was[i] = flag;
        } else {
            TRY(get_ll_at(&TV_SITES[i], t, TV_NAMES[i], &v->was[i]));
        }
        v->now[i] = v->was[i];
    }
    TRY(attacker_load(&v->a, t, 1));
    cfg = v->a.cfg;
    if (v->a.owner != v->owner || v->a.special_range != 0 || v->a.dash_cooldown != 0)
        return 1;
    v->seq_mode = v->a.attack_sequence_mode;
    TRY(get_truth(cfg, N_reselects_every_visit, &flag));
    if (flag)
        return 1;
    static PyObject **const HOOKS[] = {&N__dasher, &N__starting_attack, &N__turn};
    for (size_t i = 0; i < sizeof(HOOKS) / sizeof(HOOKS[0]); i++) {
        OWN(part, v->chain, *HOOKS[i]);
        Py_DECREF(part);
        if (part != Py_None)
            return 1;
    }
    TRY(get_ll(cfg, N_hit_speed, &v->hit_speed));
    TRY(get_ll(cfg, N_load_time, &v->load_time));
    TRY(get_ll(cfg, N_burst_delay, &v->burst_delay));
    if (v->hit_speed < 0 || v->burst_delay < 0)
        return 1;
    TRY(get_ll(t, N_attack_sequence_index, &v->seq_index));
    TRY(get_truth(t, N_movement_component_active, &v->mover));
    TRY(entity_flags(v->owner, &v->flags));
    TRY(get_ll(v->owner, N_deploy_countdown, &v->deploy_countdown));
    OWN(v->globals, t, N_globals);
    OWN(v->outcome, v->chain, N_outcome);
    OWN(v->index, v->chain, N_index);
    OWN(v->vq, v->chain, N_validator_queries);
    part = PyDict_GetItemWithError(TV_VALIDATOR_CLASSES, (PyObject *)Py_TYPE(v->vq));
    if (part != Py_True)
        return PyErr_Occurred() ? -1 : 1;
    v->kept = Py_NewRef(Py_False);
    /* the ranges */
    int st = 0;
    if (!(v->entry = sequence_entry(t, cfg, &st)))
        return st;
    v->base_range = v->a.range;
    TRY(entry_override(v->entry, N_range_override, &v->base_range));
    TRY(get_ll(cfg, N_minimum_range, &v->minimum));
    TRY(entry_override(v->entry, N_minimum_range_override, &v->minimum));
    if (v->add_radius) {
        TRY(get_ll(cfg, STR_RADIUS, &value));
        v->base_range += value;
        if (v->minimum >= 1)
            v->minimum += value;
    }
    OWN(part, t, N_reference);
    st = ref_load(&v->ref, part);
    if (!st)
        st = ref_load(&v->old, part);
    Py_DECREF(part);
    TRY(st);
    /* the attack step */
    int neutral;
    v->multiplier = 1.0;
    TRY(unbuffed(v->unit, &neutral));
    if (!neutral) {
        OWN(part, v->unit, N_attack_multiplier);
        PyObject *value_obj = PyObject_CallNoArgs(part);
        Py_DECREF(part);
        if (!value_obj)
            return -1;
        v->multiplier = PyFloat_AsDouble(value_obj);
        Py_DECREF(value_obj);
        if (v->multiplier == -1.0 && PyErr_Occurred())
            return -1;
        if (scaled(v, STEP_MS) == 0)
            return 1;
    }
    /* the movement component's share */
    PyObject *movement, *context;
    OWN(movement, v->unit, N_movement);
    context = ga(v->chain, N__dash_movement);
    Py_XDECREF(context);
    if (!context || context != movement)
        st = context ? 1 : -1;
    static PyObject **const BLOCKS[] = {&N_dash_immune_ms, &N_pushback_in_flight,
                                        &N_block_countdown};
    for (int i = 0; i < 3 && !st && movement != Py_None; i++) {
        if (!(st = get_ll(movement, *BLOCKS[i], &value)) && value != 0)
            st = 1;
    }
    Py_DECREF(movement);
    TRY(st);
    return row_columns_settled(v);
}

static int aim_body(Aim *v)
{
    long long z, value;
    int keep, skip, tail = 1;
    TRY(aim_load(v));
    skip = (int)N_(skip_selection_next_visit);
    N_(skip_selection_next_visit) = 0;
    N_(load_timer_ms) = count_down(N_(load_timer_ms));
    N_(retarget_cooldown_ms) = count_down(N_(retarget_cooldown_ms));
    if (v->ref.view != Py_None) {
        N_(last_reference_x) = v->ref.x;
        N_(last_reference_y) = v->ref.y;
        TRY(z_total(v->ref.entity, &z));
        N_(last_reference_z) = z;
    } else if (N_(charge_strike)) {
        return 1;
    }
    TRY(get_ll(v->a.cfg, N_special_charge_time, &value));
    if (value >= 1)
        N_(special_charge_timer_ms) += STEP_MS;
    TRY(keeps_reference(v, &keep));
    if (!keep)
        TRY(reselect(v, skip));
    TRY(attack(v, &tail));
    /* TargetingVisit._tail, nothing having been hit */
    if (tail && N_(burst_delay_timer_ms) >= 1) {
        long long next = N_(burst_delay_timer_ms) + STEP_MS;
        N_(burst_delay_timer_ms) = next < v->burst_delay ? next : 0;
    }
    if (v->resume) {
        PyObject *speeds;
        OWN(speeds, v->unit, N_speed_config);
        int st = get_ll(speeds, N_speed, &value);
        Py_DECREF(speeds);
        TRY(st);
        v->state = value > 0 ? ST_MOVING : ST_STANDING;
    }
    return 0;
}

/* Sets obj.name to value (borrowed) unless it is that object already. */
static int put(PyObject *obj, PyObject *name, PyObject *value)
{
    PyObject *held = ga(obj, name);
    if (!held)
        return -1;
    Py_DECREF(held);
    return held == value ? 0 : PyObject_SetAttr(obj, name, value);
}

/* Writes the visit's results; only errors (-1) from here on. */
static int aim_commit(Aim *v)
{
    for (int i = 0; i < T_COUNT; i++) {
        if (v->now[i] == v->was[i])
            continue;
        if (TV_COLUMNS[i].is_bool
                ? PyObject_SetAttr(v->t, TV_NAMES[i], v->now[i] ? Py_True : Py_False) < 0
                : set_ll(v->t, TV_NAMES[i], v->now[i]) < 0)
            return -1;
    }
    if (v->new_reference &&
        (PyObject_SetAttr(v->t, N_previous_reference, v->old.view) < 0 ||
         PyObject_SetAttr(v->t, N_reference, v->ref.view) < 0))
        return -1;
    PUT(v->owner, N_state, v->state, v->state0);
    if (put(v->t, N_kept_by_pending_damage_check, v->kept) < 0 ||
        put(v->chain, N_selection_done, v->selected ? Py_True : Py_False) < 0 ||
        put(v->chain, N_selection_result, v->selected ? v->ref.view : Py_None) < 0 ||
        put(v->outcome, N_resume_requested, v->resume ? Py_True : Py_False) < 0)
        return -1;
    return put(v->outcome, N_route_preparation_requested, v->prepare ? Py_True : Py_False);
}

/* targeting_visit(battle, unit, entity, add_radius, closer, building_extra, crown_extra)
 *   -> True when the visit is done, False (nothing changed) to run the Python one. The
 *   numbers are the globals of candidate_selector_select and AttackRange. */
static PyObject *targeting_visit(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    Aim v;
    int st;
    if (nargs != 7 || !TV_CHAIN || !MV_FLAGS) {
        PyErr_SetString(PyExc_TypeError, "targeting_visit: 7 arguments, after both setups");
        return NULL;
    }
    memset(&v, 0, sizeof(v));
    v.battle = args[0];
    v.unit = args[1];
    v.owner = args[2];
    if ((st = get_ll(v.owner, N_state, &v.state)) < 0)
        return NULL;
    v.state0 = v.state;
    if (st || (v.state != ST_MOVING && v.state != ST_ATTACKING && v.state != ST_STANDING &&
               v.state != ST_DEPLOYING))
        Py_RETURN_FALSE;
    v.add_radius = PyObject_IsTrue(args[3]);
    st = v.add_radius < 0 ? -1 : 0;
    if (!st && !(st = as_ll(args[4], &v.closer)) && !(st = as_ll(args[5], &v.building_extra)) &&
        !(st = as_ll(args[6], &v.crown_extra))) {
        v.chain = ga(v.unit, N_selection);
        v.t = v.chain ? ga(v.unit, N_target) : NULL;
        st = v.t ? aim_body(&v) : -1;
    }
    if (!st)
        st = aim_commit(&v);
    aim_clear(&v);
    if (st < 0)
        return NULL;
    return PyBool_FromLong(st == 0);
}

/* targeting_setup(validate, validator_classes, sequence_rows, jump_heights, chain_type,
 *                 default_flags) */
static PyObject *targeting_setup(PyObject *self, PyObject *args)
{
    PyObject *validate, *classes, *rows, *heights, *chain, *flags;
    if (!PyArg_ParseTuple(args, "OO!O!O!OO", &validate, &PyDict_Type, &classes, &PyDict_Type,
                          &rows, &PyDict_Type, &heights, &chain, &flags))
        return NULL;
    const FlagBit bits[] = {
        {"no_attack", &F_NO_ATTACK},
        {"lock_target", &F_LOCK_TARGET},
        {"ignore_range_extension_to_keep_target", &F_IGNORE_EXTENSION},
        {"untargetable", &F_UNTARGETABLE}};
    if (read_flag_bits(flags, bits, sizeof(bits) / sizeof(bits[0])) < 0)
        return NULL;
    for (int i = 0; i < T_COUNT; i++)
        if (!TV_NAMES[i] && !(TV_NAMES[i] = PyUnicode_InternFromString(TV_COLUMNS[i].name)))
            return NULL;
    Py_XSETREF(TV_VALIDATE, Py_NewRef(validate));
    Py_XSETREF(TV_VALIDATOR_CLASSES, Py_NewRef(classes));
    Py_XSETREF(TV_SEQUENCE_ROWS, Py_NewRef(rows));
    Py_XSETREF(TV_JUMP_HEIGHTS, Py_NewRef(heights));
    Py_XSETREF(TV_CHAIN, Py_NewRef(chain));
    Py_RETURN_NONE;
}

/* ------------------------------------------------------------------------------------
 * The rest of Battle.step for an ordinary board (ABI 5): build_overlay, CellGrid.swap, the
 * unit loop with _tick_unit for a unit without special blocks, and the closing passes'
 * "nothing to do" tests.
 * ------------------------------------------------------------------------------------ */

#define STEP_NAMES(X) \
    X(removed) X(dead) X(current) X(previous) X(hash) X(changed) X(footprints) \
    X(footprint_counter) X(active) X(dynamic_occlusions_enabled) X(building_cost) X(occludes) \
    X(occluder) X(moved_since_copy) X(ramp) X(rocket) X(hold_fire) X(hp) X(last_hp_seen) \
    X(activation_delay_ms) X(invisibility_restore_ms) X(decay_step) X(card) X(row) \
    X(hut_life) X(spawn_child) X(hide_time_ms) X(hide_due) X(pending_damage_duration_ms) \
    X(_tick_unit) X(_targeting_visit) X(_movement_visit) X(spawn_immune) X(dashing) X(decay) \
    X(on_death) X(tiebreaker) X(crowns_lost) X(last_tick) X(frozen) X(first_advance) \
    X(forced_rate_steps) X(events_passed) X(events) X(section_elapsed_ms) X(section_length_ms) \
    X(rate_elapsed_ms) X(rate_length_ms) X(cooldown_elapsed_ms) X(cooldown_length_ms) X(hand) \
    X(cooldown_ms) X(slots) X(production_stop_ms) X(elixir) X(wasted) X(last_played) \
    X(last_played_field) X(last_played_option) X(last_played_copy) X(last_played_copy_field) \
    X(last_played_copy_option) X(evolution) X(before_visit) X(after_visit) X(child_spawned)
STEP_NAMES(DECLARE_NAME)

static PyObject *ST_ENTITY, *ST_COLLECTORS; /* step_setup's arguments */

/* step_setup(GridEntity, collectors): the rows with an elixir block, by name. */
static PyObject *step_setup(PyObject *self, PyObject *args)
{
    PyObject *entity, *collectors;
    if (!PyArg_ParseTuple(args, "OO!", &entity, &PyFrozenSet_Type, &collectors))
        return NULL;
    Py_XSETREF(ST_ENTITY, Py_NewRef(entity));
    Py_XSETREF(ST_COLLECTORS, Py_NewRef(collectors));
    Py_RETURN_NONE;
}

static int set_new(PyObject *obj, PyObject *name, PyObject *value)
{
    int bad = value ? PyObject_SetAttr(obj, name, value) : -1;
    Py_XDECREF(value);
    return bad;
}

/* overlay_build(grid, units) -> True when done, False (nothing changed) for Python:
 * build_overlay over the entities of the units not removed that occlude cells. */
static PyObject *overlay_build(PyObject *self, PyObject *args)
{
    PyObject *grid, *units, *overlay = NULL, *cost_obj = NULL, *old = NULL, *list = NULL;
    static long long box[MAX_NEAR][4];
    long long width, height, cost, v, x, y, radius, id, side;
    uint32_t hashes[2] = {0, 0};
    Py_ssize_t count = 0;
    int flag, flag2, st = 0;
    if (!PyArg_ParseTuple(args, "OO!", &grid, &PyList_Type, &units))
        return NULL;
#define STOP(s)              \
    do {                     \
        st = (s);            \
        goto done;           \
    } while (0)
#define READ(expr)           \
    do {                     \
        if ((st = (expr)))   \
            goto done;       \
    } while (0)
    READ(get_truth(grid, N_dynamic_occlusions_enabled, &flag));
    if (!flag || !ST_ENTITY || PyList_GET_SIZE(units) > MAX_NEAR)
        STOP(1);
    READ(get_ll(grid, N_width, &width));
    READ(get_ll(grid, N_height, &height));
    if (!(cost_obj = ga(grid, N_building_cost)) || !(overlay = ga(grid, N_current)) ||
        !(old = ga(grid, N_hash)))
        STOP(-1);
    READ(as_ll(cost_obj, &cost));
    if (!PyList_Check(overlay) || PyList_GET_SIZE(overlay) != width * height ||
        !PyList_Check(old) || PyList_GET_SIZE(old) != 2)
        STOP(1);
    for (Py_ssize_t i = 0; i < PyList_GET_SIZE(units); i++) {
        PyObject *unit = PyList_GET_ITEM(units, i);
        PyObject *e = ga(unit, N_entity);
        if (!e)
            STOP(-1);
        Py_DECREF(e); /* the unit keeps it: nothing here runs code that drops it */
        if ((PyObject *)Py_TYPE(e) != ST_ENTITY)
            STOP(1);
        READ(get_truth(e, N_occludes, &flag));
        if (!flag) {
            READ(get_truth(e, N_occluder, &flag));
            if (!flag)
                continue;
            READ(get_truth(e, N_movement_component, &flag));
            READ(get_truth(e, N_moved_since_copy, &flag2));
            if (flag && flag2)
                continue;
        }
        READ(get_truth(unit, N_removed, &flag));
        if (flag)
            continue;
        READ(get_ll(e, STR_TYPE, &v));
        if (v != TYPE_CHARACTER)
            continue;
        READ(get_ll(e, STR_RADIUS, &radius));
        READ(get_ll(e, STR_X, &x));
        READ(get_ll(e, STR_Y, &y));
        READ(get_ll(e, STR_SIDE, &side));
        READ(get_ll(e, N_id, &id));
        /* rasterize; Java's division truncates toward zero */
        long long ax = (x - 1) / CELL * CELL + CELL, ay = (y - 1) / CELL * CELL + CELL;
        if (ax - radius >= 0 && ay - radius >= 0 && ax + radius < width * CELL &&
            ay + radius < height * CELL) {
            box[count][0] = (ax - radius) / CELL;
            box[count][1] = (ax + radius - 1) / CELL;
            box[count][2] = (ay - radius) / CELL;
            box[count][3] = (ay + radius - 1) / CELL;
            count++;
        }
        if (side == 0 || side == 1)
            hashes[side] = ((hashes[side] << 1) | (hashes[side] >> 31)) + (uint32_t)(id + 9);
    }
    long long was[2];
    for (int k = 0; k < 2; k++) {
        was[k] = PyLong_AsLongLong(PyList_GET_ITEM(old, k));
        if (was[k] == -1 && PyErr_Occurred())
            STOP(-1);
    }
    for (Py_ssize_t i = 0; i < count; i++)
        for (long long row = box[i][2]; row <= box[i][3]; row++)
            for (long long col = box[i][0]; col <= box[i][1]; col++)
                READ(as_ll(PyList_GET_ITEM(overlay, (Py_ssize_t)(row * width + col)), &v));
    /* the writes */
    if (!(list = PyList_New(count)))
        STOP(-1);
    for (Py_ssize_t i = 0; i < count; i++) {
        const long long *b = box[i];
        PyObject *packed = PyLong_FromLongLong(
            ((b[1] << 16) | (b[0] << 24) | (b[2] << 8) | b[3]) & 0xFFFFFFFFLL);
        if (!packed)
            STOP(-1);
        PyList_SET_ITEM(list, i, packed);
        for (long long row = b[2]; row <= b[3]; row++)
            for (long long col = b[0]; col <= b[1]; col++) {
                Py_ssize_t at = (Py_ssize_t)(row * width + col);
                PyObject *held = PyList_GET_ITEM(overlay, at);
                if (held != cost_obj && PyLong_AsLongLong(held) < cost)
                    PyList_SetItem(overlay, at, Py_NewRef(cost_obj));
            }
    }
    if (PyObject_SetAttr(grid, N_footprints, list) < 0 ||
        set_new(grid, N_footprint_counter, PyLong_FromLong(0)) < 0 ||
        set_new(grid, N_active, PyLong_FromLong(1)) < 0 ||
        set_new(grid, N_hash, Py_BuildValue("[ii]", (int)hashes[0], (int)hashes[1])) < 0)
        STOP(-1);
    for (int k = 0; k < 2; k++)
        if (set_new(grid, k ? N_change_flags : N_changed,
                    Py_BuildValue("[ii]", (int)hashes[0] != was[0], (int)hashes[1] != was[1])) < 0)
            STOP(-1);
done:
    Py_XDECREF(overlay);
    Py_XDECREF(cost_obj);
    Py_XDECREF(old);
    Py_XDECREF(list);
    if (st < 0)
        return NULL;
    return PyBool_FromLong(st == 0);
}

/* zero_list(list): every entry becomes 0. */
static PyObject *zero_list(PyObject *self, PyObject *list)
{
    if (!PyList_Check(list)) {
        PyErr_SetString(PyExc_TypeError, "zero_list: a list");
        return NULL;
    }
    PyObject *zero = PyLong_FromLong(0), **item = ((PyListObject *)list)->ob_item;
    Py_ssize_t size = PyList_GET_SIZE(list), i = 0;
    const uintptr_t z = (uintptr_t)zero;
    while (i < size) {
        /* nearly all are 0 already: eight at a time */
        if (i + 8 <= size &&
            !(((uintptr_t)item[i] ^ z) | ((uintptr_t)item[i + 1] ^ z) |
              ((uintptr_t)item[i + 2] ^ z) | ((uintptr_t)item[i + 3] ^ z) |
              ((uintptr_t)item[i + 4] ^ z) | ((uintptr_t)item[i + 5] ^ z) |
              ((uintptr_t)item[i + 6] ^ z) | ((uintptr_t)item[i + 7] ^ z))) {
            i += 8;
            continue;
        }
        if (item[i] != zero)
            Py_SETREF(item[i], Py_NewRef(zero)); /* ints: no code runs */
        i++;
    }
    Py_DECREF(zero);
    Py_RETURN_NONE;
}

static PyObject *visit_of(PyCFunctionFast visit, PyObject *battle, PyObject *unit, PyObject *e,
                          PyObject *const *globals, Py_ssize_t count)
{
    PyObject *args[7] = {battle, unit, e};
    for (Py_ssize_t i = 0; i < count; i++)
        args[3 + i] = globals[i];
    return visit(NULL, args, 3 + count);
}

/* Is unit.name None? */
static __inline int get_none_at(SlotEntry *site, PyObject *obj, PyObject *name, int *out)
{
    PyObject *v = ga_at(site, obj, name);
    if (!v)
        return -1;
    *out = v == Py_None;
    Py_DECREF(v);
    return 0;
}
#define get_none(obj, name, out) get_none_at(SITE, (obj), (name), (out))

/* Battle._tick_unit for a unit that stands, walks, attacks or deploys and has none of the
 * special blocks: 0 done, 1 (nothing changed) for Python, -1 error. globals: the four
 * numbers targeting_visit takes, the first two of which are movement_visit's. */
static int tick_one(PyObject *battle, PyObject *unit, PyObject *const *globals)
{
    long long state, value, countdown, pending;
    int flag, st;
    PyObject *e, *obj, *done;
    OWN(e, unit, N_entity);
    Py_DECREF(e); /* the unit keeps it */
    if ((PyObject *)Py_TYPE(e) != ST_ENTITY)
        return 1;
#define NEEDS_NONE(name)                      \
    do {                                      \
        TRY(get_none(unit, name, &flag));     \
        if (!flag)                            \
            return 1;                         \
    } while (0)
#define NEEDS_FALSE(obj, name)                \
    do {                                      \
        TRY(get_truth(obj, name, &flag));     \
        if (flag)                             \
            return 1;                         \
    } while (0)
    NEEDS_NONE(N_ramp);
    NEEDS_NONE(N_rocket);
    NEEDS_FALSE(e, N_attached);
    TRY(get_ll(e, N_state, &state));
    if (state != ST_STANDING && state != ST_MOVING && state != ST_ATTACKING &&
        state != ST_DEPLOYING)
        return 1;
    TRY(get_truth(unit, N_hold_fire, &flag));
    if (flag) {
        /* a sleeping King: Python wakes it */
        long long seen, hit_points = 0;
        TRY(get_ll(unit, N_activation_delay_ms, &value));
        TRY(get_ll(unit, N_last_hp_seen, &seen));
        OWN(obj, unit, N_hp);
        st = obj == Py_None ? 0 : get_ll(obj, N_hit_points, &hit_points);
        Py_DECREF(obj);
        TRY(st);
        return value >= 0 || hit_points != seen;
    }
    if (PyObject_GetOptionalAttr(unit, N_invisibility_restore_ms, &obj) < 0)
        return -1;
    if (!obj)
        return 1;
    st = as_ll(obj, &value);
    Py_DECREF(obj);
    TRY(st);
    if (value != 0)
        return 1;
    for (int i = 0; i < 2; i++) {
        if (!(obj = i ? ga(unit, N_row) : ga(unit, N_card)))
            return -1;
        st = PySet_Contains(ST_COLLECTORS, obj);
        Py_DECREF(obj);
        TRY(st);
    }
    NEEDS_NONE(N_hut_life);
    NEEDS_FALSE(unit, N_spawn_child);
    NEEDS_FALSE(unit, N_hide_time_ms);
    NEEDS_FALSE(unit, N_underground);
    TRY(get_ll(e, N_delay, &value));
    TRY(get_ll(e, N_pending_damage_duration_ms, &pending));
    TRY(get_truth(unit, N_decay_step, &flag));
    if (flag && state != ST_DEPLOYING) {
        OWN(obj, unit, N_hp);
        done = obj == Py_None ? Py_NewRef(Py_False) : PyObject_CallMethodNoArgs(obj, N_decay);
        Py_DECREF(obj);
        if (!done)
            return -1;
        flag = PyObject_IsTrue(done);
        Py_DECREF(done);
        if (flag < 0)
            return -1;
        if (flag) {
            if (!(done = PyObject_CallMethodOneArg(battle, N_on_death, unit)))
                return -1;
            Py_DECREF(done);
            return 0;
        }
        /* from here on an unexpected value is an error, not a way back */
        if (get_ll(e, N_delay, &value) || get_ll(e, N_pending_damage_duration_ms, &pending)) {
            if (!PyErr_Occurred())
                PyErr_SetString(PyExc_OverflowError, "units_tick: a timer out of range");
            return -1;
        }
    }
    if (state == ST_DEPLOYING) {
        long long speed;
        TRY(get_ll(unit, N_deploy_countdown, &countdown));
        OWN(obj, unit, N_speed_config);
        st = get_ll(obj, N_speed, &speed);
        Py_DECREF(obj);
        TRY(st);
        /* the writes begin */
        if (set_ll(unit, N_deploy_countdown, count_down(countdown)) < 0 ||
            (pending && set_ll(e, N_pending_damage_duration_ms, count_down(pending)) < 0) ||
            (count_down(countdown) == 0 &&
             set_ll(e, N_state, speed > 0 ? ST_MOVING : ST_STANDING) < 0))
            return -1;
    } else {
        if (pending && set_ll(e, N_pending_damage_duration_ms, count_down(pending)) < 0)
            return -1;
        if (!(done = visit_of(targeting_visit, battle, unit, e, globals, 4)))
            return -1;
        Py_DECREF(done);
        if (done != Py_True) {
            if (!(done = PyObject_CallMethodObjArgs(battle, N__targeting_visit, unit, e, NULL)))
                return -1;
            Py_DECREF(done);
            if ((st = get_ll(e, N_delay, &value))) {
                if (st > 0)
                    PyErr_SetString(PyExc_OverflowError, "entity.delay");
                return -1;
            }
        }
        if (set_ll(e, N_delay, value + STEP_MS) < 0)
            return -1;
    }
    if (!(done = visit_of(movement_visit, battle, unit, e, globals, 2)))
        return -1;
    Py_DECREF(done);
    if (done != Py_True) {
        if (!(done = PyObject_CallMethodObjArgs(battle, N__movement_visit, unit, e, Py_False,
                                                NULL)))
            return -1;
        Py_DECREF(done);
    }
    return 0;
}

/* One unit's visit: tick_one, or battle._tick_unit for a unit it does not take. */
static int tick_unit(PyObject *battle, PyObject *unit, PyObject *const *globals)
{
    int st = tick_one(battle, unit, globals);
    if (st > 0) {
        PyObject *done = PyObject_CallMethodOneArg(battle, N__tick_unit, unit);
        st = done ? 0 : -1;
        Py_XDECREF(done);
    }
    return st;
}

static int call_hook(PyObject *runtime, PyObject *name, PyObject *unit, PyObject *child)
{
    PyObject *done = PyObject_CallMethodObjArgs(runtime, name, unit, child, NULL);
    Py_XDECREF(done);
    return done ? 0 : -1;
}

static int is_gone(PyObject *unit, int *gone)
{
    TRY(get_truth(unit, N_removed, gone));
    if (!*gone)
        TRY(get_truth(unit, N_dead, gone));
    return 0;
}

/* An evolved body's visit with the runtime's hooks around it, as in Battle.step. */
static int tick_evolved(PyObject *battle, PyObject *unit, PyObject *runtime,
                        PyObject *const *globals)
{
    PyObject *units;
    int gone;
    if (call_hook(runtime, N_before_visit, unit, NULL) < 0 || is_gone(unit, &gone) < 0)
        return -1;
    if (gone)
        return 0;
    OWN(units, battle, N_units);
    Py_ssize_t made = PyObject_Size(units);
    Py_DECREF(units);
    if (made < 0 || tick_unit(battle, unit, globals) < 0)
        return -1;
    OWN(units, battle, N_units);
    PyObject *children = PySequence_GetSlice(units, made, PY_SSIZE_T_MAX);
    Py_DECREF(units);
    if (!children)
        return -1;
    int st = 0;
    for (Py_ssize_t i = 0; !st && i < PyList_GET_SIZE(children); i++)
        st = call_hook(runtime, N_child_spawned, unit, PyList_GET_ITEM(children, i));
    Py_DECREF(children);
    return st < 0 ? -1 : call_hook(runtime, N_after_visit, unit, NULL);
}

/* units_tick(battle, units, add_radius, closer, building_extra, crown_extra, runtime): the
 * unit loop of Battle.step; runtime is the evolution runtime, or None while it is off. */
static PyObject *units_tick(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    if (nargs != 7 || !PyList_Check(args[1]) || !ST_ENTITY || !TV_CHAIN || !MV_FLAGS) {
        PyErr_SetString(PyExc_TypeError, "units_tick: 7 arguments, after the setups");
        return NULL;
    }
    PyObject *units = PySequence_Tuple(args[1]);
    if (!units)
        return NULL;
    int st = 0;
    for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(units) && st >= 0; i++) {
        PyObject *unit = PyTuple_GET_ITEM(units, i);
        int gone, plain = 1;
        st = is_gone(unit, &gone);
        if (st || gone)
            continue;
        if (args[6] != Py_None && (st = get_none(unit, N_evolution, &plain)) < 0)
            break;
        st = plain ? tick_unit(args[0], unit, args + 2)
                   : tick_evolved(args[0], unit, args[6], args + 2);
    }
    Py_DECREF(units);
    if (st < 0)
        return NULL;
    Py_RETURN_NONE;
}

/* units_settled(units) -> True when Battle._cleanup has nothing to do for any of them. */
static PyObject *units_settled(PyObject *self, PyObject *units)
{
    if (!PyList_Check(units))
        Py_RETURN_FALSE;
    for (Py_ssize_t i = 0; i < PyList_GET_SIZE(units); i++) {
        PyObject *unit = PyList_GET_ITEM(units, i), *part;
        int removed, dead, immune = 0, st;
        long long state = 0, hit_points = 0;
        if (!(st = get_truth(unit, N_removed, &removed)) && !removed &&
            !(st = get_truth(unit, N_dead, &dead)) && !dead &&
            (st = PyObject_GetOptionalAttr(unit, N_spawn_immune, &part)) >= 0) {
            if (part) {
                immune = PyObject_IsTrue(part);
                Py_DECREF(part);
            }
            st = immune;
            if (!st && !(st = (part = ga(unit, N_entity)) ? 0 : -1)) {
                st = get_ll(part, N_state, &state);
                Py_DECREF(part);
            }
            if (!st && state != ST_DEPLOYING && state != ST_WAITING_TO_DEPLOY &&
                !(st = (part = ga(unit, N_hp)) ? 0 : -1)) {
                st = part == Py_None ? 1 : get_ll(part, N_hit_points, &hit_points);
                Py_DECREF(part);
                if (!st)
                    st = hit_points <= 0;
            }
        } else if (!st) {
            st = 1;
        }
        if (st < 0)
            return NULL;
        if (st)
            Py_RETURN_FALSE;
    }
    Py_RETURN_TRUE;
}
#undef STOP

/* units_undecayed(units) -> True when Battle._tick_decay changes none of them (no unit with
 * hit points is dashing). */
static PyObject *units_undecayed(PyObject *self, PyObject *units)
{
    if (!PyList_Check(units))
        Py_RETURN_FALSE;
    for (Py_ssize_t i = 0; i < PyList_GET_SIZE(units); i++) {
        PyObject *e = ga(PyList_GET_ITEM(units, i), N_entity);
        unsigned long long flags = 0;
        int st = e ? entity_flags(e, &flags) : -1;
        Py_XDECREF(e);
        if (st < 0)
            return NULL;
        if (st || (flags & F_DASHING))
            Py_RETURN_FALSE;
    }
    Py_RETURN_TRUE;
}

static int king_stands(PyObject *battle, PyObject *units)
{
    static PyObject *king_name;
    int found = 0;
    (void)battle;
    if (!king_name && !(king_name = PyUnicode_InternFromString("king")))
        return -1;
    for (Py_ssize_t i = 0; i < PyList_GET_SIZE(units) && found != 3; i++) {
        PyObject *unit = PyList_GET_ITEM(units, i), *kind = ga(unit, N_kind), *hp;
        long long side, hit_points;
        int flag, is_king;
        if (!kind)
            return -1;
        is_king = kind == king_name || PyObject_RichCompareBool(kind, king_name, Py_EQ);
        Py_DECREF(kind);
        if (is_king < 0)
            return -1;
        if (!is_king)
            continue;
        TRY(get_truth(unit, N_removed, &flag));
        if (flag)
            continue;
        TRY(get_ll(unit, STR_SIDE, &side));
        if (side < 0 || side > 1 || (found & (1 << side)))
            return 1;
        TRY(get_truth(unit, N_dead, &flag));
        if (flag)
            return 1;
        OWN(hp, unit, N_hp);
        int st = hp == Py_None ? 1 : get_ll(hp, N_hit_points, &hit_points);
        Py_DECREF(hp);
        TRY(st);
        if (hit_points < 1)
            return 1;
        found |= 1 << (int)side;
    }
    return found != 3;
}

/* undecided(battle) -> True when Battle._check_win changes nothing: both kings stand, no
 * side has three crowns, the clock ends nothing and no tiebreaker runs. */
static PyObject *undecided(PyObject *self, PyObject *battle)
{
    PyObject *units = NULL, *lost = NULL;
    long long time_ms, c[2] = {0, 0};
    int st, flag;
    if (!(st = get_truth(battle, N_tiebreaker, &flag)) && !(st = flag) &&
        !(st = get_ll(battle, N_time_ms, &time_ms))) {
        units = ga(battle, N_units);
        lost = units ? ga(battle, N_crowns_lost) : NULL;
        if (!lost)
            st = -1;
        else if (!PyList_Check(units) || !PyList_Check(lost) || PyList_GET_SIZE(lost) != 2)
            st = 1;
        else if (!(st = as_ll(PyList_GET_ITEM(lost, 0), &c[0])) &&
                 !(st = as_ll(PyList_GET_ITEM(lost, 1), &c[1])) &&
                 !(st = c[0] >= 3 || c[1] >= 3 || time_ms >= 300000 ||
                        (time_ms >= 180000 && c[0] != c[1])))
            st = king_stands(battle, units);
    }
    Py_XDECREF(units);
    Py_XDECREF(lost);
    if (st < 0)
        return NULL;
    return PyBool_FromLong(st == 0);
}

/* clock_advance(timeline, tick) -> True when Timeline.advance(tick) only moved the three
 * counters, and they are moved; False (nothing changed) for Python. */
static int clock_step(PyObject *clock, long long tick)
{
    long long last, time_ms, elapsed[3], length[3], passed, forced, delta;
    int frozen, first;
    PyObject *events;
    TRY(get_ll(clock, N_last_tick, &last));
    TRY(get_truth(clock, N_frozen, &frozen));
    TRY(get_truth(clock, N_first_advance, &first));
    if (last < 0 || last == tick || frozen)
        return 1;
    TRY(get_ll(clock, N_time_ms, &time_ms));
    TRY(get_ll(clock, N_forced_rate_steps, &forced));
    TRY(get_ll(clock, N_events_passed, &passed));
    TRY(get_ll(clock, N_section_elapsed_ms, &elapsed[0]));
    TRY(get_ll(clock, N_section_length_ms, &length[0]));
    TRY(get_ll(clock, N_rate_elapsed_ms, &elapsed[1]));
    TRY(get_ll(clock, N_rate_length_ms, &length[1]));
    TRY(get_ll(clock, N_cooldown_elapsed_ms, &elapsed[2]));
    TRY(get_ll(clock, N_cooldown_length_ms, &length[2]));
    OWN(events, clock, N_events);
    int more = !PyList_Check(events) || passed < PyList_GET_SIZE(events);
    Py_DECREF(events);
    delta = tick * STEP_MS - time_ms;
    if (more || forced >= 1 || (elapsed[0] + delta >= length[0] && length[0] >= 1) ||
        elapsed[1] + delta >= length[1] || (elapsed[2] + delta >= length[2] && length[2] >= 1))
        return 1;
    if ((first && PyObject_SetAttr(clock, N_first_advance, Py_False) < 0) ||
        set_ll(clock, N_last_tick, tick) < 0 || set_ll(clock, N_time_ms, tick * STEP_MS) < 0 ||
        set_ll(clock, N_section_elapsed_ms, elapsed[0] + delta) < 0 ||
        set_ll(clock, N_rate_elapsed_ms, elapsed[1] + delta) < 0 ||
        set_ll(clock, N_cooldown_elapsed_ms, elapsed[2] + delta) < 0)
        return -1;
    return 0;
}

static PyObject *clock_advance(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    long long tick;
    if (nargs != 2) {
        PyErr_SetString(PyExc_TypeError, "clock_advance: 2 arguments");
        return NULL;
    }
    int st = as_ll(args[1], &tick);
    if (!st)
        st = clock_step(args[0], tick);
    if (st < 0)
        return NULL;
    return PyBool_FromLong(st == 0);
}

/* side_visit(side, full_bar_ms, max_mana) -> True when MatchSide.visit is done: no slot to
 * refill, the regeneration and the copies; False (nothing changed) for Python. */
static int side_step(PyObject *side, long long full_bar, long long max_mana)
{
    long long cooldown, stop, elixir, wasted, slot;
    PyObject *hand, *slots, *value;
    OWN(hand, side, N_hand);
    int st = get_ll(hand, N_cooldown_ms, &cooldown);
    if (!st && cooldown - STEP_MS <= 0) {
        slots = ga(hand, N_slots);
        st = !slots ? -1 : !PyList_Check(slots);
        for (Py_ssize_t i = 0; !st && i < PyList_GET_SIZE(slots); i++)
            if (!(st = as_ll(PyList_GET_ITEM(slots, i), &slot)))
                st = slot == -1; /* EMPTY */
        Py_XDECREF(slots);
    }
    if (!st)
        st = get_ll(side, N_production_stop_ms, &stop);
    if (!st)
        st = stop >= 1 || full_bar < 1 || get_ll(side, N_elixir, &elixir);
    if (!st)
        st = get_ll(side, N_wasted, &wasted);
    long long step = full_bar < 1 ? 0 : max_mana * 500000 / full_bar, cap = max_mana * 10000;
    if (!st)
        st = step < 1 || elixir < 0;
    if (!st && cooldown != 0)
        st = set_ll(hand, N_cooldown_ms, count_down(cooldown));
    Py_DECREF(hand);
    if (PyErr_Occurred())
        return -1;
    TRY(st);
    if (elixir + step > cap && set_ll(side, N_wasted, wasted + elixir + step - cap) < 0)
        return -1;
    if (set_ll(side, N_elixir, elixir + step < cap ? elixir + step : cap) < 0)
        return -1;
    for (int i = 0; i < 3; i++) {
        value = i == 0 ? ga(side, N_last_played)
                       : i == 1 ? ga(side, N_last_played_field) : ga(side, N_last_played_option);
        if (set_new(side, i == 0 ? N_last_played_copy
                                 : i == 1 ? N_last_played_copy_field : N_last_played_copy_option,
                    value) < 0)
            return -1;
    }
    return 0;
}

static PyObject *side_visit(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    long long full_bar, max_mana;
    if (nargs != 3) {
        PyErr_SetString(PyExc_TypeError, "side_visit: 3 arguments");
        return NULL;
    }
    int st = as_ll(args[1], &full_bar);
    if (!st)
        st = as_ll(args[2], &max_mana);
    if (!st)
        st = side_step(args[0], full_bar, max_mana);
    if (st < 0)
        return NULL;
    return PyBool_FromLong(st == 0);
}

/* fill_attributes(obj, attributes): battle_snapshot._set_attributes, obj.__dict__ updated
 * with the attributes under interned names. */
static PyObject *fill_attributes(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    PyObject *held, *key, *value;
    Py_ssize_t at = 0;
    if (nargs != 2 || !PyDict_CheckExact(args[1])) {
        PyErr_SetString(PyExc_TypeError, "fill_attributes: an object and a dict");
        return NULL;
    }
    if (!(held = PyObject_GetAttrString(args[0], "__dict__")))
        return NULL;
    while (PyDict_Next(args[1], &at, &key, &value)) {
        Py_INCREF(key);
        if (PyUnicode_CheckExact(key))
            PyUnicode_InternInPlace(&key);
        int st = PyDict_SetItem(held, key, value);
        Py_DECREF(key);
        if (st < 0) {
            Py_DECREF(held);
            return NULL;
        }
    }
    Py_DECREF(held);
    Py_RETURN_NONE;
}

/* slot_offset(member) -> where a __slots__ member lives in its object, -1 for another kind */
static PyObject *slot_offset(PyObject *self, PyObject *member)
{
    if (!Py_IS_TYPE(member, &PyMemberDescr_Type))
        return PyLong_FromLong(-1);
    const PyMemberDef *def = ((PyMemberDescrObject *)member)->d_member;
    return PyLong_FromSsize_t(def->type == Py_T_OBJECT_EX && !(def->flags & Py_READONLY)
                                  ? def->offset : -1);
}

/* The slots of obj named by a layout (int64 offsets), or NULL with an error. */
static const int64_t *layout_of(PyObject *obj, PyObject *layout, Py_ssize_t *n)
{
    if (!PyBytes_CheckExact(layout)) {
        PyErr_SetString(PyExc_TypeError, "a layout is bytes");
        return NULL;
    }
    const int64_t *at = (const int64_t *)PyBytes_AS_STRING(layout);
    *n = PyBytes_GET_SIZE(layout) / (Py_ssize_t)sizeof(int64_t);
    for (Py_ssize_t i = 0; i < *n; i++)
        if (at[i] < (int64_t)sizeof(PyObject) ||
            at[i] + (int64_t)sizeof(PyObject *) > Py_TYPE(obj)->tp_basicsize) {
            PyErr_SetString(PyExc_ValueError, "a layout of another class");
            return NULL;
        }
    return at;
}

/* take_slots(obj, layout, missing) -> the slots' values, missing for an unset one */
static PyObject *take_slots(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    Py_ssize_t n;
    if (nargs != 3) {
        PyErr_SetString(PyExc_TypeError, "take_slots: 3 arguments");
        return NULL;
    }
    const int64_t *at = layout_of(args[0], args[1], &n);
    PyObject *out = at ? PyTuple_New(n) : NULL;
    for (Py_ssize_t i = 0; out && i < n; i++) {
        PyObject *value = *(PyObject **)((char *)args[0] + at[i]);
        PyTuple_SET_ITEM(out, i, Py_NewRef(value ? value : args[2]));
    }
    return out;
}

/* fill_object(obj, layout, missing, slots, names, values): the slots of take_slots, and
 * obj.__dict__ updated with values under the interned names (a list, or None). */
static PyObject *fill_object(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    Py_ssize_t n;
    if (nargs != 6 || !PyTuple_CheckExact(args[3])) {
        PyErr_SetString(PyExc_TypeError, "fill_object: 6 arguments, the slots a tuple");
        return NULL;
    }
    const int64_t *at = layout_of(args[0], args[1], &n);
    if (!at)
        return NULL;
    if (PyTuple_GET_SIZE(args[3]) != n) {
        PyErr_SetString(PyExc_ValueError, "fill_object: slots of another layout");
        return NULL;
    }
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *value = PyTuple_GET_ITEM(args[3], i);
        if (value != args[2])
            Py_XSETREF(*(PyObject **)((char *)args[0] + at[i]), Py_NewRef(value));
    }
    if (args[4] == Py_None)
        Py_RETURN_NONE;
    if (!PyList_CheckExact(args[4]) || !PyTuple_CheckExact(args[5]) ||
        PyList_GET_SIZE(args[4]) != PyTuple_GET_SIZE(args[5])) {
        PyErr_SetString(PyExc_TypeError, "fill_object: a list of names and their values");
        return NULL;
    }
    PyObject *held = PyObject_GetAttrString(args[0], "__dict__");
    if (!held)
        return NULL;
    for (Py_ssize_t i = 0; i < PyList_GET_SIZE(args[4]); i++) {
        PyObject **name = &((PyListObject *)args[4])->ob_item[i];
        if (PyUnicode_CheckExact(*name) && !PyUnicode_CHECK_INTERNED(*name))
            PyUnicode_InternInPlace(name);
        if (PyDict_SetItem(held, *name, PyTuple_GET_ITEM(args[5], i)) < 0) {
            Py_DECREF(held);
            return NULL;
        }
    }
    Py_DECREF(held);
    Py_RETURN_NONE;
}

/* units_having(units, name) -> the units whose attribute is there and not None. */
static PyObject *units_having(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    if (nargs != 2 || !PyList_Check(args[0])) {
        PyErr_SetString(PyExc_TypeError, "units_having: a list and a name");
        return NULL;
    }
    PyObject *out = PyList_New(0), *value;
    for (Py_ssize_t i = 0; out && i < PyList_GET_SIZE(args[0]); i++) {
        PyObject *unit = Py_NewRef(PyList_GET_ITEM(args[0], i));
        int bad = PyObject_GetOptionalAttr(unit, args[1], &value) < 0;
        if (!bad && value && value != Py_None)
            bad = PyList_Append(out, unit) < 0;
        Py_XDECREF(value);
        Py_DECREF(unit);
        if (bad)
            Py_CLEAR(out);
    }
    return out;
}

typedef char sites_fit[__COUNTER__ < sizeof(SITES) / sizeof(SITES[0]) ? 1 : -1];

static PyMethodDef METHODS[] = {
    {"route_search", route_search, METH_VARARGS, "Grid route search (see the file comment)."},
    {"spatial_query", spatial_query, METH_VARARGS, "SpatialIndex bucket walk (see the file comment)."},
    {"target_validate", target_validate, METH_VARARGS, "The targeting validator (targeting section)."},
    {"target_scan", target_scan, METH_VARARGS, "The candidate selector's loop (targeting section)."},
    {"reference_in_range", reference_in_range, METH_VARARGS, "RangeTest.reference_in_range (targeting section)."},
    {"default_target_xpos", default_target_xpos, METH_VARARGS, "SelectionChain.default_target (targeting section)."},
    {"index_rebuild", index_rebuild, METH_VARARGS, "SpatialIndex.rebuild (index section)."},
    {"box_query", box_query, METH_VARARGS, "SpatialIndex.query by the boxes of index_rebuild (see the file header)."},
    {"index_columns", index_columns, METH_VARARGS, "SpatialIndex._build_columns (index section)."},
    {"index_views", index_views, METH_VARARGS, "SelectionChain.candidates (index section)."},
    {"movement_setup", movement_setup, METH_VARARGS, "The Python objects movement_visit uses (movement section)."},
    {"movement_visit", (PyCFunction)(void (*)(void))movement_visit, METH_FASTCALL, "Battle._movement_visit (movement section)."},
    {"step_setup", step_setup, METH_VARARGS, "The Python objects the step section uses."},
    {"overlay_build", overlay_build, METH_VARARGS, "footprint_overlay.build_overlay (step section)."},
    {"zero_list", zero_list, METH_O, "Every entry of a list becomes 0."},
    {"units_tick", (PyCFunction)(void (*)(void))units_tick, METH_FASTCALL, "The unit loop of Battle.step (step section)."},
    {"units_settled", units_settled, METH_O, "Whether Battle._cleanup has nothing to do (step section)."},
    {"fill_attributes", (PyCFunction)(void (*)(void))fill_attributes, METH_FASTCALL, "battle_snapshot._set_attributes."},
    {"slot_offset", slot_offset, METH_O, "Where a __slots__ member lives, or -1."},
    {"take_slots", (PyCFunction)(void (*)(void))take_slots, METH_FASTCALL, "The values of an object's slots."},
    {"fill_object", (PyCFunction)(void (*)(void))fill_object, METH_FASTCALL, "Sets an object's slots and instance dict."},
    {"units_having", (PyCFunction)(void (*)(void))units_having, METH_FASTCALL, "The units whose attribute is there and not None."},
    {"units_undecayed", units_undecayed, METH_O, "Whether Battle._tick_decay changes nothing (step section)."},
    {"undecided", undecided, METH_O, "Whether Battle._check_win changes nothing (step section)."},
    {"clock_advance", (PyCFunction)(void (*)(void))clock_advance, METH_FASTCALL, "Timeline.advance between two sections (step section)."},
    {"side_visit", (PyCFunction)(void (*)(void))side_visit, METH_FASTCALL, "MatchSide.visit without a refill (step section)."},
    {"targeting_setup", targeting_setup, METH_VARARGS, "The Python objects targeting_visit uses (targeting visit section)."},
    {"targeting_visit", (PyCFunction)(void (*)(void))targeting_visit, METH_FASTCALL, "Battle._targeting_visit (targeting visit section)."},
    {NULL, NULL, 0, NULL}};

static struct PyModuleDef MODULE = {PyModuleDef_HEAD_INIT, "_speedups", NULL, -1, METHODS};

PyMODINIT_FUNC PyInit__speedups(void)
{
    STR_TYPE = PyUnicode_InternFromString("type");
    STR_SIDE = PyUnicode_InternFromString("side");
    STR_X = PyUnicode_InternFromString("x");
    STR_Y = PyUnicode_InternFromString("y");
    STR_RADIUS = PyUnicode_InternFromString("collision_radius");
    if (!STR_TYPE || !STR_SIDE || !STR_X || !STR_Y || !STR_RADIUS)
        return NULL;
#define INTERN_NAME(n)                             \
    if (!(N_##n = PyUnicode_InternFromString(#n))) \
        return NULL;
    NAMES(INTERN_NAME)
    MOVEMENT_NAMES(INTERN_NAME)
    TARGETING_NAMES(INTERN_NAME)
    STEP_NAMES(INTERN_NAME)
    if (!(HEIST_KEY = PyUnicode_InternFromString("HeistStorage3")))
        return NULL;
    PyObject *m = PyModule_Create(&MODULE);
    if (!m)
        return NULL;
    if (PyModule_AddIntConstant(m, "ABI_VERSION", ABI_VERSION) < 0 ||
        PyModule_AddStringConstant(m, "SOURCE_SHA256", CRSIM_SOURCE_SHA256) < 0) {
        Py_DECREF(m);
        return NULL;
    }
    return m;
}
