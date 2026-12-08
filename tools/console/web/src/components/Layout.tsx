// The console's layout, in one place: every page is a PageHeader (ui.tsx), then grids, sections and at most
// one split, and all of them turn on the width the page has (Layout.module.css), never the window's. A page
// takes SimpleGrid from here, not from Mantine; layout.test.ts holds it.
import type { ReactNode } from 'react';
import { Box, getSpacing, type BoxProps, type ElementProps, type MantineSpacing } from '@mantine/core';
import { colsVars, type Cols } from './gridCols';
import classes from './Layout.module.css';

interface GridProps extends BoxProps, ElementProps<'div'> {
  cols: Cols;
  spacing?: MantineSpacing;
  verticalSpacing?: MantineSpacing;
}

export function SimpleGrid({ cols, spacing = 'md', verticalSpacing = spacing, ...rest }: GridProps) {
  return <Box className={classes.grid} __vars={{ ...colsVars(cols), '--gap-x': getSpacing(spacing), '--gap-y': getSpacing(verticalSpacing) }} {...rest} />;
}

/** A rail beside the content. With a `picker`, a narrow page shows that instead of the rail; without, the rail stacks above. */
export function SplitPage({ rail, picker, children }: { rail: ReactNode; picker?: ReactNode; children: ReactNode }) {
  return (
    <div className={classes.split}>
      {picker ? <div className={classes.picker}>{picker}</div> : null}
      <div className={classes.rail} data-has-picker={picker ? true : undefined}>{rail}</div>
      <div className={classes.content}>{children}</div>
    </div>
  );
}
