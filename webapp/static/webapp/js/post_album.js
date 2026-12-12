/* Album mosaic for post cards (webapp/_post_card.html).

   An album's pictures and videos are the tiles of one <div class="post-album" data-album>,
   which the stylesheet draws as a grid of equal cells. Once the proportions of every
   tile are known — a picture has loaded, a video has its metadata — this script gives
   each tile the place Telegram's apps give it: up to four tiles, one of a few fixed
   arrangements picked from their shapes (wide, narrow, square); five and more, or a
   panorama among them, rows of one to four tiles, whichever split brings the album
   closest to a 3:4 box. A tile whose file is not stored counts as a square.

   The places are percentages of a box that keeps the album's proportions
   (--album-ratio), so the mosaic follows the card's width with no further work;
   the gap between tiles is --album-gap, taken from the tiles' inner edges. */
(function() {
    'use strict';

    // The narrowest a tile gets, of the album's width (100 px of 430 in Telegram Desktop).
    var MIN_SIDE = 100 / 430;
    // The least left to the middle tile of a row of three under a wide first tile.
    var MIN_MIDDLE = MIN_SIDE / 2;
    // Rows of tiles aim at a box this tall, of its width.
    var ROWS_HEIGHT = 4 / 3;
    // Shapes kept for the rows: a tile is cropped to stay inside them.
    var ROWS_MAX_RATIO = 2.75;
    var ROWS_MIN_RATIO = 2 / 3;
    // A file that has not answered by then is laid out as a square, and placed again if it does.
    var SETTLE_MS = 4000;
    var EDGE = 1e-6;

    function rect(x, y, w, h) {
        return { x: x, y: y, w: w, h: h };
    }

    function sum(values) {
        return values.reduce(function(a, b) { return a + b; }, 0);
    }

    // 'w'ide, 'n'arrow or s'q'uare, one letter per tile.
    function shapes(ratios) {
        return ratios.map(function(r) { return r > 1.2 ? 'w' : (r < 0.8 ? 'n' : 'q'); }).join('');
    }

    function layoutTwo(r, average) {
        var kinds = shapes(r);
        var h;
        if (kinds === 'ww' && average > 1.4 && r[1] - r[0] < 0.2) {
            // Two panoramas: one above the other.
            h = Math.min(1 / r[0], 1 / r[1], 0.5);
            return [rect(0, 0, 1, h), rect(0, h, 1, h)];
        }
        if (kinds === 'ww' || kinds === 'qq') {
            h = Math.min(0.5 / r[0], 0.5 / r[1], 1);
            return [rect(0, 0, 0.5, h), rect(0.5, 0, 0.5, h)];
        }
        // Side by side, each as wide as its shape asks at a common height.
        var second = Math.min(Math.max(0.4, (1 / r[0]) / (1 / r[0] + 1 / r[1])), 1 - 1.5 * MIN_SIDE);
        var first = 1 - second;
        h = Math.min(1, first / r[0], second / r[1]);
        return [rect(0, 0, first, h), rect(first, 0, second, h)];
    }

    function layoutThree(r) {
        if (shapes(r)[0] === 'n') {
            // A tall first tile on the left, the other two stacked on its right.
            var thirdH = Math.min(0.5, r[1] / (r[2] + r[1]));
            var secondH = 1 - thirdH;
            var rightW = Math.max(MIN_SIDE, Math.min(0.5, thirdH * r[2], secondH * r[1]));
            var leftW = Math.min(r[0], 1 - rightW);
            return [rect(0, 0, leftW, 1), rect(leftW, 0, rightW, secondH), rect(leftW, secondH, rightW, thirdH)];
        }
        // The first tile across the top, the other two under it.
        var firstH = Math.min(1 / r[0], 0.66);
        var restH = Math.min(1 - firstH, 0.5 / r[1], 0.5 / r[2]);
        return [rect(0, 0, 1, firstH), rect(0, firstH, 0.5, restH), rect(0.5, firstH, 0.5, restH)];
    }

    function layoutFour(r) {
        if (shapes(r)[0] === 'w') {
            // The first tile across the top, a row of three under it.
            var h0 = Math.min(1 / r[0], 0.66);
            var h = 1 / (r[1] + r[2] + r[3]);
            var w0 = Math.max(MIN_SIDE, Math.min(0.4, h * r[1]));
            var w2 = Math.max(MIN_SIDE, 0.33, h * r[3]);
            var w1 = 1 - w0 - w2;
            if (w1 < MIN_MIDDLE) {
                w0 -= (MIN_MIDDLE - w1) / 2;
                w2 -= (MIN_MIDDLE - w1) / 2;
                w1 = MIN_MIDDLE;
            }
            var h1 = Math.min(1 - h0, h);
            return [rect(0, 0, 1, h0), rect(0, h0, w0, h1), rect(w0, h0, w1, h1), rect(w0 + w1, h0, w2, h1)];
        }
        // The first tile down the left, a column of three on its right.
        var leftW = Math.min(r[0], 0.6);
        var w = 1 / (1 / r[1] + 1 / r[2] + 1 / r[3]);
        var firstH = w / r[1];
        var secondH = w / r[2];
        var rightW = Math.max(MIN_SIDE, Math.min(1 - leftW, w));
        return [
            rect(0, 0, leftW, 1),
            rect(leftW, 0, rightW, firstH),
            rect(leftW, firstH, rightW, secondH),
            rect(leftW, firstH + secondH, rightW, 1 - firstH - secondH)
        ];
    }

    // Every way to split `count` tiles over two, three or four rows: at most three tiles a row,
    // four in the last of four rows and, when the tiles are narrow, in the middle one of three.
    function rowSplits(count, average) {
        var splits = [];
        var a, b, c;
        for (a = 1; a < count; a++) {
            if (a <= 3 && count - a <= 3) splits.push([a, count - a]);
        }
        var middle = average < 0.85 ? 4 : 3;
        for (a = 1; a < count - 1; a++) {
            for (b = 1; b < count - a; b++) {
                if (a <= 3 && b <= middle && count - a - b <= 3) splits.push([a, b, count - a - b]);
            }
        }
        for (a = 1; a < count - 2; a++) {
            for (b = 1; b < count - a - 1; b++) {
                for (c = 1; c < count - a - b; c++) {
                    if (a <= 3 && b <= 3 && c <= 3 && count - a - b - c <= 4) splits.push([a, b, c, count - a - b - c]);
                }
            }
        }
        if (!splits.length) {
            // More tiles than an album of Telegram holds: rows of three.
            var rows = [];
            for (a = count; a > 0; a -= 3) rows.push(Math.min(3, a));
            splits.push(rows);
        }
        return splits;
    }

    function layoutRows(ratios, average) {
        var r = ratios.map(function(ratio) {
            return average > 1.1 ?
                Math.min(Math.max(ratio, 1), ROWS_MAX_RATIO) :
                Math.min(Math.max(ratio, ROWS_MIN_RATIO), 1);
        });
        var best = null;
        var bestCost = Infinity;
        rowSplits(r.length, average).forEach(function(counts) {
            var heights = [];
            var offset = 0;
            counts.forEach(function(n) {
                // A row fills the width: its height follows from the shapes it holds.
                heights.push(1 / sum(r.slice(offset, offset + n)));
                offset += n;
            });
            var cost = Math.abs(sum(heights) - ROWS_HEIGHT);
            // A row too low to read, and a row shorter than the one above it, both count against a split.
            if (Math.min.apply(null, heights) < MIN_SIDE) cost *= 1.5;
            for (var i = 1; i < counts.length; i++) {
                if (counts[i - 1] > counts[i]) {
                    cost *= 1.5;
                    break;
                }
            }
            if (cost < bestCost) {
                bestCost = cost;
                best = { counts: counts, heights: heights };
            }
        });
        var rects = [];
        var index = 0;
        var y = 0;
        best.counts.forEach(function(n, row) {
            var x = 0;
            for (var col = 0; col < n; col++) {
                var w = col === n - 1 ? 1 - x : r[index] * best.heights[row];
                rects.push(rect(x, y, w, best.heights[row]));
                x += w;
                index += 1;
            }
            y += best.heights[row];
        });
        return rects;
    }

    // The tiles' places for these width / height ratios, as fractions of a box of `ratio` proportions.
    function layout(ratios) {
        var count = ratios.length;
        // The mean shape, a square counted in with the tiles — as Telegram Desktop does: two 3:2
        // pictures then sit side by side, and only two 16:9 ones are stacked.
        var average = (1 + sum(ratios)) / (count + 1);
        var panorama = ratios.some(function(r) { return r > 2; });
        var rects;
        if (count >= 5 || panorama) rects = layoutRows(ratios, average);
        else if (count === 2) rects = layoutTwo(ratios, average);
        else if (count === 3) rects = layoutThree(ratios);
        else rects = layoutFour(ratios);
        var width = Math.max.apply(null, rects.map(function(t) { return t.x + t.w; }));
        var height = Math.max.apply(null, rects.map(function(t) { return t.y + t.h; }));
        return {
            ratio: width / height,
            rects: rects.map(function(t) { return rect(t.x / width, t.y / height, t.w / width, t.h / height); })
        };
    }

    // Width over height of a tile's picture or video; null while its file has not told.
    function ratioOf(tile) {
        var media = tile.querySelector('img, video');
        if (!media) return 1;
        if (media.tagName === 'IMG') {
            if (media.naturalWidth && media.naturalHeight) return media.naturalWidth / media.naturalHeight;
            return media.complete ? 1 : null;
        }
        if (media.videoWidth && media.videoHeight) return media.videoWidth / media.videoHeight;
        return media.error || media.readyState >= 1 ? 1 : null;
    }

    // A CSS length: `fraction` of the box, moved or shortened by `halves` half gaps.
    function length(fraction, halves) {
        var percent = (fraction * 100).toFixed(4) + '%';
        if (!halves) return percent;
        return 'calc(' + percent + (halves > 0 ? ' + ' : ' - ') + Math.abs(halves) + ' * var(--album-gap) / 2)';
    }

    function place(album, tiles, box) {
        album.style.setProperty('--album-ratio', box.ratio.toFixed(4));
        box.rects.forEach(function(t, i) {
            // Half a gap off every edge that faces another tile; the album's own edges stay flush.
            var left = t.x > EDGE ? 1 : 0;
            var top = t.y > EDGE ? 1 : 0;
            var right = t.x + t.w < 1 - EDGE ? 1 : 0;
            var bottom = t.y + t.h < 1 - EDGE ? 1 : 0;
            var style = tiles[i].style;
            style.left = length(t.x, left);
            style.top = length(t.y, top);
            style.width = length(t.w, -(left + right));
            style.height = length(t.h, -(top + bottom));
        });
        album.classList.add('is-laid-out');
    }

    function setUp(album) {
        var tiles = Array.prototype.slice.call(album.querySelectorAll('.post-album-tile'));
        // An album with no stored file keeps the grid: there is no shape to follow.
        if (tiles.length < 2 || !album.querySelector('img, video')) return;
        var settled = false;
        var placed = '';

        function attempt() {
            var ratios = [];
            for (var i = 0; i < tiles.length; i++) {
                var ratio = ratioOf(tiles[i]);
                if (ratio === null) {
                    if (!settled) return;
                    ratio = 1;
                }
                ratios.push(ratio);
            }
            var key = ratios.join(',');
            if (key === placed) return;
            placed = key;
            place(album, tiles, layout(ratios));
        }

        tiles.forEach(function(tile) {
            var media = tile.querySelector('img, video');
            if (!media) return;
            ['load', 'loadedmetadata', 'error'].forEach(function(name) {
                media.addEventListener(name, attempt);
            });
        });
        attempt();
        setTimeout(function() {
            settled = true;
            attempt();
        }, SETTLE_MS);
    }

    function init() {
        Array.prototype.forEach.call(document.querySelectorAll('[data-album]'), setUp);
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
