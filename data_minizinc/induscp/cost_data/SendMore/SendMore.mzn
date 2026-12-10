% Cryptarithm: word1 + word2 = word3
include "alldifferent.mzn";

array[1..3] of string: words;        % [word1, word2, word3], lowercase

% distinct letters in order of first appearance
array[int] of string: chars = [c | w in words, c in string_split(w, "")];
array[int] of string: letters = [chars[i] | i in index_set(chars) where not exists(j in 1..i-1)(chars[j] = chars[i])];
int: L = length(letters);

% position of a letter in `letters`
function int: id(string: c) = sum(k in 1..L where letters[k] = c)(k);

array[1..L] of var 0..9: d;          % digit assigned to each letter

% numeric value of a word
function var int: val(string: w) =
  let { array[int] of string: cs = string_split(w, ""); int: n = length(cs) }
  in sum(i in 1..n)(d[id(cs[i])] * pow(10, n - i));

var int: v3 = val(words[3]);

constraint alldifferent(d);

% leading letters cannot be zero
constraint forall(w in words)(d[id(string_split(w, "")[1])] != 0);

constraint val(words[1]) + val(words[2]) = v3;

solve satisfy;

output ["my answer is \(fix(v3))\n"];
