# Sample project

A made-up bakery. It follows Google's LookML best practices: explicit includes instead of
wildcards for views, `relationship` on every join, a primary key in every view, lowercase
names, `from` only to join one view twice, and refinements in their own files.

Two models share most files, but each has its own `customers` view and only `marketing`
includes the refinement of `orders`.
