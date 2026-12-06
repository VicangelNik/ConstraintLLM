% Cryptarithm: word1 + word2 = word3
include "alldifferent.mzn";

int: L;                              % number of distinct letters
array[int] of int: w1;               % word1 as letter ids
array[int] of int: w2;
array[int] of int: w3;

array[1..L] of var 0..9: d;          % digit assigned to each letter

% numeric value of a word, given as a list of letter ids
function var int: val(array[int] of int: w) =
  sum(i in index_set(w))(d[w[i]] * pow(10, length(w) - i));

var int: v1 = val(w1);
var int: v2 = val(w2);
var int: v3 = val(w3);

constraint alldifferent(d);

% leading letters cannot be zero
constraint d[w1[min(index_set(w1))]] != 0;
constraint d[w2[min(index_set(w2))]] != 0;
constraint d[w3[min(index_set(w3))]] != 0;

constraint v1 + v2 = v3;

solve satisfy;

output ["my answer is \(fix(v3))\n"];