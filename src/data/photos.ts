import categorySets from './categories.json';
import gallery from './gallery.json';

type Photo = {
  id: string; title: string; category1: string[]; category2: string[];
  width: number; height: number; alt: string; description: string; date?: string;
};

export const categoryGroups = categorySets;
export const categories = categorySets.main;
export const photos: Photo[] = gallery;
