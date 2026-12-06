import { Routes } from '@angular/router';

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'index' },
  { path: 'index', title: 'Slate', loadComponent: () => import('./features/home/home').then((m) => m.Home) },
  { path: 'admin', loadChildren: () => import('./features/admin/admin.routes').then((m) => m.routes) },
  { path: '**', redirectTo: 'index' },
];
